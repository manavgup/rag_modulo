#!/usr/bin/env python3
"""Temporary proof only: measured OIDC subject and tightly scoped read-only APIs."""

import os
import re
import subprocess
import sys
from collections.abc import Mapping
from typing import Any

import cloud_oidc_preflight as production

BRANCH_REF = "refs/heads/proof/cloud-oidc-e2e-647"
WORKFLOW_REF = f"{production.REPOSITORY}/.github/workflows/cloud-oidc-readonly-proof.yml@{BRANCH_REF}"
BASE = "5a44d7811028a52a3ede00c3ea8c842abff2e6e0"
AWS_ROLE = "rag-oidc-proof-647-readonly"
AZURE_GROUP = "rag-ephemeral-oidc647"
PROOF_PATHS = {
    ".github/workflows/cloud-oidc-readonly-proof.yml",
    "deployment/oidc/proof-647/README.md",
    "deployment/oidc/proof-647/bootstrap-aws-readonly.sh",
    "deployment/oidc/proof-647/bootstrap-azure-readonly.sh",
    "scripts/cloud_oidc_readonly_proof.py",
    "tests/unit/test_cloud_oidc_readonly_proof.py",
}


def validate_context(env: Mapping[str, str]) -> str:
    expected = env.get("EXPECTED_SHA", "")
    production.require(
        re.fullmatch(r"[0-9a-f]{40}", expected) is not None
        and env.get("GITHUB_SHA") == expected
        and env.get("GITHUB_WORKFLOW_SHA") == expected,
        "Missing or different reviewed proof SHA",
    )
    production.require(
        env.get("GITHUB_REPOSITORY") == production.REPOSITORY
        and env.get("GITHUB_REPOSITORY_ID") == production.REPOSITORY_ID
        and env.get("GITHUB_REPOSITORY_OWNER_ID") == production.OWNER_ID
        and env.get("GITHUB_REF") == BRANCH_REF
        and env.get("GITHUB_EVENT_NAME") == "push"
        and env.get("GITHUB_RUN_ATTEMPT") == "1"
        and env.get("GITHUB_WORKFLOW_REF") == WORKFLOW_REF
        and env.get("GITHUB_RUN_ID", "").isdigit(),
        "Unauthorized proof context",
    )
    provider = env.get("PROVIDER", "")
    production.require(provider in production.AUDIENCES, "Unauthorized proof provider")
    return provider


def provenance(expected_sha: str) -> None:
    parent_line = subprocess.check_output(["git", "rev-list", "--parents", "-n1", "HEAD"], text=True).strip()
    production.require(parent_line == f"{expected_sha} {BASE}", "Unexpected proof ancestry")
    changes = subprocess.check_output(["git", "diff", "--name-status", BASE, "HEAD"], text=True).splitlines()
    production.require(
        set(changes) == {f"A\t{path}" for path in PROOF_PATHS} and len(changes) == len(PROOF_PATHS),
        "Unexpected proof changes; stop before token request",
    )
    print("Measured claims commit is exact parent; only six reviewed read-only proof files added.")


def validate_claims(claims: Mapping[str, Any], provider: str, env: Mapping[str, str]) -> None:
    target = f"rag-cloud-proof-{provider}"
    exact = {
        "iss": production.ISSUER,
        "aud": production.AUDIENCES[provider],
        # Both actual subjects were measured in GitHub run 52186770794.
        "sub": f"repo:{production.REPOSITORY}:environment:{target}",
        "repository": production.REPOSITORY,
        "repository_id": production.REPOSITORY_ID,
        "repository_owner_id": production.OWNER_ID,
        "ref": BRANCH_REF,
        "ref_type": "branch",
        "event_name": "push",
        "environment": target,
        "workflow_ref": WORKFLOW_REF,
        "workflow_sha": env["EXPECTED_SHA"],
        "sha": env["EXPECTED_SHA"],
        "run_id": env["GITHUB_RUN_ID"],
        "run_attempt": "1",
    }
    production.require(
        all(claims.get(key) == value for key, value in exact.items()), "Unexpected measured proof claims"
    )


def validate_config(provider: str, env: Mapping[str, str]) -> None:
    if provider == "aws":
        account = env.get("AWS_ACCOUNT_ID", "")
        production.require(re.fullmatch(r"[0-9]{12}", account) is not None, "Missing or invalid AWS account ID")
        production.require(
            env.get("AWS_ROLE_ARN") == f"arn:aws:iam::{account}:role/rag-modulo/{AWS_ROLE}",
            "Unexpected AWS proof role; stop",
        )
    elif provider == "azure":
        production.config("azure", env)
        production.require(env.get("AZURE_TARGET_RESOURCE_GROUP") == AZURE_GROUP, "Unexpected exact Azure proof group")
    else:
        raise production.PreflightError("Unknown provider")


def read_aws(env: Mapping[str, str]) -> None:
    validate_config("aws", env)
    account = env["AWS_ACCOUNT_ID"]
    identity = production.read_json("aws", "sts", "get-caller-identity", "--region", "ca-central-1", "--output", "json")
    production.require(
        identity.get("Account") == account
        and identity.get("Arn")
        == f"arn:aws:sts::{account}:assumed-role/{AWS_ROLE}/rag-oidc-proof-647-{env['GITHUB_RUN_ID']}",
        "Wrong AWS proof role or account",
    )
    print("AWS OIDC authentication PASS: actual STS identity matches exact proof-only role/account.", flush=True)
    # Free Tier's official endpoint is us-east-1, separate from regional compute metadata.
    plan = production.read_json(
        "aws",
        "freetier",
        "get-account-plan-state",
        "--region",
        "us-east-1",
        "--output",
        "json",
        "--query",
        "{accountId:accountId,accountPlanType:accountPlanType,accountPlanStatus:accountPlanStatus}",
    )
    kind, status = plan.get("accountPlanType"), plan.get("accountPlanStatus")
    production.require(
        plan.get("accountId") == account
        and kind in {"FREE", "PAID"}
        and status in {"NOT_STARTED", "ACTIVE", "EXPIRED"},
        "Unknown AWS plan state; no deployment eligibility claim",
    )
    print(f"AWS plan state: {kind} / {status}", flush=True)
    if kind == "FREE":
        print(
            "DEPLOYMENT BLOCKED: Free account plan does not admit selected m6a sizes; no upgrade requested.", flush=True
        )
    offerings = production.read_json(
        "aws",
        "ec2",
        "describe-instance-type-offerings",
        "--region",
        "ca-central-1",
        "--location-type",
        "region",
        "--filters",
        "Name=instance-type,Values=m6a.2xlarge,m6a.4xlarge",
        "--output",
        "json",
    )
    sizes = {
        item["InstanceType"]
        for item in offerings["InstanceTypeOfferings"]
        if item["Location"] == "ca-central-1" and item["InstanceType"] in production.AWS_SIZES
    }
    quota = production.read_json(
        "aws",
        "service-quotas",
        "get-service-quota",
        "--region",
        "ca-central-1",
        "--service-code",
        "ec2",
        "--quota-code",
        "L-1216C47A",
        "--output",
        "json",
    )["Quota"]
    limit = quota.get("Value")
    production.require(
        quota.get("QuotaCode") == "L-1216C47A"
        and quota.get("ServiceCode") == "ec2"
        and type(limit) in (float, int)
        and 0 <= limit < 1_000_000,
        "Unexpected AWS quota response",
    )
    print("Actual ca-central-1 offerings:", ", ".join(sorted(sizes)) or "none", flush=True)
    print(f"Actual Standard on-demand vCPU quota limit: {limit:g}", flush=True)
    production.require(kind == "PAID" and status == "ACTIVE", "AWS deployment eligibility BLOCKED: account plan")
    production.require(
        production.AWS_SIZES.issubset(sizes) and limit >= 16, "AWS deployment eligibility BLOCKED: offering/quota"
    )
    print(
        "Read-only preflight passed. Total quota is NOT free headroom, plan authorization, capacity or spend approval."
    )


def main(args: list[str], env: Mapping[str, str]) -> None:
    provider = validate_context(env)
    production.require(
        len(args) == 1 and args[0] in {"provenance", "claims", "config", "read-only"}, "Invalid proof command"
    )
    if args[0] == "provenance":
        provenance(env["EXPECTED_SHA"])
    elif args[0] == "claims":
        validate_claims(production.get_claims(provider, env), provider, env)
        print("Actual GitHub claim matches measured temporary proof subject, reviewed SHA and environment.")
    elif args[0] == "config":
        validate_config(provider, env)
        print("Exact read-only proof identity configuration valid; identifiers omitted.")
    else:
        validate_config(provider, env)
        if provider == "aws":
            read_aws(env)
        else:
            production.preflight_azure(env)
            print(
                "Azure OIDC proof PASS (target RG Reader only). Owner separately verifies quota/SKU; no subscription role granted."
            )


if __name__ == "__main__":
    try:
        main(sys.argv[1:], os.environ)
    except production.PreflightError as error:
        sys.exit(str(error))
    except Exception:
        sys.exit("Unexpected read-only proof failure; raw provider/identity details omitted")
