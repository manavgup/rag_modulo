"""Owner-only exact account-global GitHub identity provider read/check/create.

This is a shared account prerequisite, not a disposable deployment resource.
A pre-existing provider is never modified, managed, adopted or deleted.
The optional create-only path is explicitly approved by exact desired-state
digest and records provenance. The provider remains outside run retirement,
even when created here; deleting a shared trust anchor requires separate review.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

HOST = "token.actions.githubusercontent.com"
URL = "https://" + HOST
AUDIENCE = "sts.amazonaws.com"
TAGS = [{"Key": "ManagedBy", "Value": "rag-modulo-owner-bootstrap"},
        {"Key": "Purpose", "Value": "shared-github-oidc-prerequisite"}]


def need(ok, message):
    if not ok:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def desired(account):
    need(re.fullmatch(r"[0-9]{12}", account), "Exact approved AWS account required")
    return {"account": account, "arn": f"arn:aws:iam::{account}:oidc-provider/{HOST}",
            "url": URL, "client_ids": [AUDIENCE], "tags": TAGS,
            "operation": "create-only-if-absent", "retirement": "never-delete-shared"}


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def aws(*args, absent=False):
    out = subprocess.run(["aws", "--region", "us-east-1", "--output", "json",
                          "--no-cli-pager", *args], capture_output=True, text=True,
                         timeout=90, check=False)
    if out.returncode:
        if absent and re.search(r"\(NoSuchEntity(?:Exception)?\)", out.stderr):
            return None
        raise RuntimeError("AWS identity prerequisite operation failed; not proof of absence")
    return json.loads(out.stdout or "{}")


def inspect_provider(call, spec):
    return call("iam", "get-open-id-connect-provider", "--open-id-connect-provider-arn",
                spec["arn"], absent=True)


def verify_provider(provider):
    need(provider and provider["Url"] in (HOST, URL)
         and AUDIENCE in provider["ClientIDList"],
         "Existing GitHub OIDC provider is incompatible; do not modify it")


def ensure(call, account, *, approval="", execute=False):
    spec = desired(account)
    identity = call("sts", "get-caller-identity")
    need(identity["Account"] == account and not identity["Arn"].endswith(":root"),
         "Use exact approved non-root owner administration session")
    existing = inspect_provider(call, spec)
    if existing is not None:
        verify_provider(existing)
        return {"status": "PRESENT_UNCHANGED", "desired_sha256": digest(spec),
                "arn": spec["arn"], "created_by_this_invocation": False}
    if not execute:
        return {"status": "MISSING_PREVIEW_ONLY", "desired_sha256": digest(spec),
                "arn": spec["arn"], "created_by_this_invocation": False}
    need(approval == "APPROVED GITHUB OIDC CREATE " + digest(spec),
         "Explicit owner approval of exact create-only provider is missing")
    # No add-client-id, update, tag-existing, delete or broad trust operations.
    made = call("iam", "create-open-id-connect-provider", "--url", URL,
                "--client-id-list", AUDIENCE, "--tags", json.dumps(TAGS))
    need(made["OpenIDConnectProviderArn"] == spec["arn"], "Created provider ARN drift")
    observed = inspect_provider(call, spec)
    verify_provider(observed)
    need({x["Key"]: x["Value"] for x in observed.get("Tags", [])}
         == {x["Key"]: x["Value"] for x in TAGS},
         "New provider ownership tags not verified")
    return {"status": "CREATED_SHARED_PREREQUISITE", "desired_sha256": digest(spec),
            "arn": spec["arn"], "created_by_this_invocation": True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--account", required=True)
    parser.add_argument("--execute-owner-approved-create", action="store_true")
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    try:
        if args.execute_owner_approved_create:
            need(args.receipt is not None and not args.receipt.exists(),
                 "Fresh private ownership receipt path required")
        result = ensure(aws, args.account,
                        approval=os.environ.get("OWNER_GITHUB_OIDC_APPROVAL", ""),
                        execute=args.execute_owner_approved_create)
        if args.receipt:
            fd = os.open(args.receipt, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                         os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(canonical(result))
        print(result["status"], "exact desired-state SHA256:", result["desired_sha256"])
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.SubprocessError):
        raise SystemExit("OIDC_PROVIDER_BLOCKED: exact owner prerequisite not verified") from None


if __name__ == "__main__":
    main()
