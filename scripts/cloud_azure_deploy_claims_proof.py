#!/usr/bin/env python3
"""Temporary pre-merge claim inspection; explicitly NOT the production #855 trust."""

import os
import re
import sys
from collections.abc import Mapping
from typing import Any

import cloud_oidc_preflight as production

BRANCH_REF = "refs/heads/proof/cloud-azure-deploy-647"
WORKFLOW_REF = f"{production.REPOSITORY}/.github/workflows/cloud-azure-deploy-claims-proof.yml@{BRANCH_REF}"


def validate_context(env: Mapping[str, str]) -> tuple[str, str]:
    expected = env.get("EXPECTED_SHA", "")
    production.require(
        re.fullmatch(r"[0-9a-f]{40}", expected) is not None
        and env.get("GITHUB_SHA") == expected
        and env.get("GITHUB_WORKFLOW_SHA") == expected,
        "Missing or mismatched reviewed SHA",
    )
    production.require(
        env.get("GITHUB_REPOSITORY") == production.REPOSITORY
        and env.get("GITHUB_REPOSITORY_ID") == production.REPOSITORY_ID
        and env.get("GITHUB_REPOSITORY_OWNER_ID") == production.OWNER_ID
        and env.get("GITHUB_REF") == BRANCH_REF
        and env.get("GITHUB_REF_TYPE") == "branch"
        and env.get("GITHUB_EVENT_NAME") == "push"
        and env.get("GITHUB_RUN_ATTEMPT") == "1"
        and env.get("GITHUB_WORKFLOW_REF") == WORKFLOW_REF
        and env.get("GITHUB_RUN_ID", "").isdigit(),
        "Unauthorized temporary proof context",
    )
    provider = env.get("PROVIDER", "")
    production.require(provider == "azure", "Unauthorized proof provider")
    return provider, expected


def validate_proof_claims(claims: Mapping[str, Any], provider: str, sha: str, run_id: str) -> str:
    """Validate raw proof claims first; do not create a production-equivalent token."""
    production.require(provider == "azure", "Unauthorized proof provider")
    target = "rag-cloud-deploy-azure-647"
    exact = {
        "iss": production.ISSUER,
        "aud": production.AUDIENCES[provider],
        "repository": production.REPOSITORY,
        "repository_id": production.REPOSITORY_ID,
        "repository_owner_id": production.OWNER_ID,
        "ref": BRANCH_REF,
        "ref_type": "branch",
        "event_name": "push",
        "environment": target,
        "workflow_ref": WORKFLOW_REF,
        "workflow_sha": sha,
        "sha": sha,
        "run_id": run_id,
        "run_attempt": "1",
    }
    production.require(all(claims.get(key) == value for key, value in exact.items()), "Unexpected proof token claims")
    sub = claims.get("sub")
    allowed = {
        f"repo:{production.REPOSITORY}:environment:{target}",
        f"repo:manavgup@{production.OWNER_ID}/rag_modulo@{production.REPOSITORY_ID}:environment:{target}",
    }
    production.require(isinstance(sub, str) and sub in allowed, "Unexpected proof subject; do not broaden trust")
    # This real non-main token MUST be rejected by the original, unmodified #855 verifier.
    try:
        production.validate_claims(claims, provider)
    except production.PreflightError:
        pass
    else:
        raise production.PreflightError("Production verifier wrongly accepted non-main proof token")
    return sub


def main(env: Mapping[str, str]) -> None:
    provider, expected_sha = validate_context(env)
    # Exact #855 reader: official HTTPS endpoint, no redirect, no JWT/token output.
    claims = production.get_claims(provider, env)
    sub = validate_proof_claims(claims, provider, expected_sha, env["GITHUB_RUN_ID"])
    print("Actual Azure deployment environment subject:", sub)
    print("Issuer:", production.ISSUER, "Audience:", production.AUDIENCES[provider])
    print("Verified exact repo IDs, proof ref, push event, workflow file and reviewed SHA:", expected_sha)
    print("Exact original #855 production verifier correctly rejected this non-main proof token.")
    print("No Azure authentication, trust grant or deployment attempted.")
    print("Main / manual-dispatch claims must still be measured separately after #855 merge.")


if __name__ == "__main__":
    try:
        main(os.environ)
    except production.PreflightError as error:
        sys.exit(str(error))
    except Exception:
        sys.exit("Unexpected proof failure; raw claims omitted")
