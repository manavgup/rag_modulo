#!/usr/bin/env python3
"""Owner CLI: exact, expiring GitHub OIDC reader; no deployment or credentials."""
import argparse
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys

ROLE = "rag-code647aws-read-preview"
PATH = "/rag-modulo/"
REGION = "ca-central-1"
ISSUER = "token.actions.githubusercontent.com"
SUBJECT = "repo:manavgup/rag_modulo:environment:rag-cloud-codeonly-aws-647"
POLICY = ROLE
QUOTA = "L-1216C47A"

class Stop(RuntimeError):
    pass

def require(value, reason):
    if not value:
        raise Stop(reason)

def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))

def utc(value):
    require(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value), "RFC3339 UTC expiry required")
    return dt.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)

def scope(account, expires):
    require(re.fullmatch(r"\d{12}", account), "Explicit 12-digit approved personal account required")
    utc(expires)
    provider = f"arn:aws:iam::{account}:oidc-provider/{ISSUER}"
    expiry = {"aws:CurrentTime": expires}
    trust = {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Federated": provider},
        "Action": "sts:AssumeRoleWithWebIdentity",
        "Condition": {"StringEquals": {f"{ISSUER}:aud": "sts.amazonaws.com",
                                       f"{ISSUER}:sub": SUBJECT},
                      "DateLessThan": expiry}}]}
    policy = {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": ["ec2:DescribeImages", "ec2:DescribeInstances",
           "ec2:DescribeCapacityReservations", "ec2:DescribeInstanceTypeOfferings",
           "ec2:DescribeInstanceTypes"], "Resource": "*",
         "Condition": {"StringEquals": {"aws:RequestedRegion": REGION}, "DateLessThan": expiry}},
        {"Effect": "Allow", "Action": "servicequotas:GetServiceQuota",
         "Resource": f"arn:aws:servicequotas:{REGION}:{account}:ec2/{QUOTA}",
         "Condition": {"DateLessThan": expiry}},
        {"Effect": "Allow", "Action": "freetier:GetAccountPlanState", "Resource": "*",
         "Condition": {"DateLessThan": expiry}},
        {"Effect": "Allow", "Action": "iam:GetOpenIDConnectProvider", "Resource": provider,
         "Condition": {"DateLessThan": expiry}}]}
    data = {"account": account, "expires_at": expires, "role": ROLE, "path": PATH,
            "max_session_duration": 3600, "provider": provider,
            "trust": trust, "policy": policy,
            "code_sha256": hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest()}
    digest = hashlib.sha256(canonical(data).encode()).hexdigest()
    tags = {"Project": "rag-modulo", "Purpose": "read-preview", "ExpiresAt": expires,
            "ScopeSha256": digest}
    return data, digest, [{"Key": k, "Value": v} for k,v in sorted(tags.items())]

def aws(*args, missing=False):
    cmd = ["aws", *args, "--region", "us-east-1", "--output", "json", "--no-cli-pager",
           "--cli-connect-timeout", "10", "--cli-read-timeout", "30"]
    env = dict(os.environ, AWS_PAGER="", AWS_CLI_AUTO_PROMPT="off", AWS_EC2_METADATA_DISABLED="true")
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=75, env=env, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Stop("AWS CLI unavailable or request timed out") from exc
    if p.returncode:
        match = re.search(r"An error occurred \(([A-Za-z0-9_.-]+)\)", p.stderr)
        code = match.group(1) if match else "UNKNOWN_CLI_ERROR"
        if missing and code in {"NoSuchEntity", "NoSuchEntityException"}:
            return None
        raise Stop(f"AWS {args[0]} {args[1]} blocked: {code}")
    if not p.stdout.strip():
        return {}
    try:
        return json.loads(p.stdout)
    except ValueError as exc:
        raise Stop("Invalid AWS API JSON") from exc

def owner(data):
    i = aws("sts", "get-caller-identity")
    require(i.get("Account") == data["account"] and isinstance(i.get("Arn"),str)
            and not i["Arn"].endswith(":root"), "STOP: existing authorized non-root personal AWS session required")

def provider(data):
    p = aws("iam", "get-open-id-connect-provider", "--open-id-connect-provider-arn", data["provider"])
    require(p.get("Url") == ISSUER and "sts.amazonaws.com" in p.get("ClientIDList", []),
            "Missing/mismatched existing OIDC provider; do not create or modify it")

def get_role():
    result = aws("iam", "get-role", "--role-name", ROLE, missing=True)
    return result["Role"] if result is not None else None

def verify_role(data, tags, role, allow_partial=False):
    require(role is not None, "Exact reader role absent")
    require(role.get("Arn") == f"arn:aws:iam::{data['account']}:role{PATH}{ROLE}"
            and role.get("Path") == PATH and role.get("RoleName") == ROLE
            and role.get("MaxSessionDuration") == data["max_session_duration"]
            and role.get("AssumeRolePolicyDocument") == data["trust"]
            and sorted(role.get("Tags",[]),key=lambda t:t["Key"]) == tags
            and not role.get("PermissionsBoundary"),
            "Role identity, trust, exact ownership tags or boundary mismatch; stop")
    require(not aws("iam", "list-attached-role-policies", "--role-name", ROLE)["AttachedPolicies"],
            "Unexpected managed policies; stop")
    require(not aws("iam", "list-instance-profiles-for-role", "--role-name", ROLE)["InstanceProfiles"],
            "Unexpected instance profile; stop")
    names = aws("iam", "list-role-policies", "--role-name", ROLE)["PolicyNames"]
    if allow_partial and names == []:
        return False
    require(names == [POLICY], "Unexpected inline policy or partial creation; stop")
    pol = aws("iam", "get-role-policy", "--role-name", ROLE, "--policy-name", POLICY)
    require(pol["PolicyDocument"] == data["policy"], "Exact reader permissions differ; stop")
    return True

def execute(mode, account, expires, approval=None):
    data, digest, tags = scope(account, expires)
    if mode in {"preview","create"}:
        remaining = (utc(expires)-dt.datetime.now(dt.timezone.utc)).total_seconds()
        require(0 < remaining <= 3*3600, "Expiry must be future and within 3 hours")
    if mode == "preview":
        return {"status": "LOCAL_PREVIEW_ONLY", "scope_sha256": digest, "scope": data, "tags": tags}
    require(re.fullmatch(r"[0-9a-f]{64}", approval or "") and approval == digest,
            "Exact approved scope digest required")
    owner(data)
    if mode != "retire":
        provider(data)
    role = get_role()
    if mode == "verify":
        verify_role(data, tags, role)
        return {"status":"EXACT_READER_VERIFIED", "role_arn":role["Arn"], "scope_sha256":digest}
    if mode == "create":
        if role is not None:
            verify_role(data,tags,role)
            return {"status":"EXISTING_EXACT_READER_VERIFIED_NO_WRITES","role_arn":role["Arn"],"scope_sha256":digest}
        # Create only the exact role. If policy attachment fails, stop; no blind retries.
        aws("iam","create-role","--role-name",ROLE,"--path",PATH,
            "--max-session-duration","3600",
            "--assume-role-policy-document",canonical(data["trust"]),
            "--tags",canonical(tags))
        role = get_role()
        require(verify_role(data,tags,role,allow_partial=True) is False,
                "Fresh role has unexpected permissions")
        aws("iam","put-role-policy","--role-name",ROLE,"--policy-name",POLICY,
            "--policy-document",canonical(data["policy"]))
        role = get_role()
        verify_role(data,tags,role)
        return {"status":"EXACT_READER_CREATED_AND_VERIFIED","role_arn":role["Arn"],"scope_sha256":digest}
    require(mode == "retire", "Unexpected mode")
    if role is None:
        return {"status":"EXACT_READER_ALREADY_ABSENT", "scope_sha256":digest}
    has_policy = verify_role(data,tags,role,allow_partial=True)
    if has_policy:
        aws("iam","delete-role-policy","--role-name",ROLE,"--policy-name",POLICY)
    aws("iam","delete-role","--role-name",ROLE)
    require(get_role() is None,"Reader retirement not verified; inspect exact role")
    return {"status":"EXACT_READER_RETIRED_AND_ABSENT","scope_sha256":digest}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("preview","create","verify","retire"))
    parser.add_argument("--account-id",required=True)
    parser.add_argument("--expires-at",required=True)
    parser.add_argument("--scope-sha256")
    a=parser.parse_args()
    try:
        print(json.dumps(execute(a.mode,a.account_id,a.expires_at,a.scope_sha256),indent=2,sort_keys=True))
    except (Stop,ValueError,KeyError,TypeError) as exc:
        print(f"STOP: {exc}",file=sys.stderr)
        return 2
    return 0

if __name__=="__main__":
    sys.exit(main())
