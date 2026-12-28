#!/usr/bin/env python3
"""Temporary protected pre-merge claims-only proof, never a provider login."""
import os
import re
import sys
from collections.abc import Mapping
from typing import Any

import cloud_oidc_preflight as original

BASE = "330dba480fc60446bfc991aa1ed2afab2eb76941"
WORKFLOW_PATH = ".github/workflows/cloud-codeonly-claims-proof.yml"
ENVIRONMENT = {provider: f"rag-cloud-codeonly-{provider}-647" for provider in original.AUDIENCES}
BRANCH = {provider: f"refs/heads/proof/code-only-{provider}-647" for provider in original.AUDIENCES}


def exact_context(env: Mapping[str, str]) -> tuple[str, str, str]:
    provider = env.get("PROVIDER", "")
    original.require(provider in ENVIRONMENT, "Invalid claims-only provider")
    sha = env.get("EXPECTED_SHA", "")
    original.require(re.fullmatch("[0-9a-f]{40}", sha) is not None,
                     "Missing approved exact proof commit")
    exact = {
        "GITHUB_REPOSITORY": original.REPOSITORY,
        "GITHUB_REPOSITORY_ID": original.REPOSITORY_ID,
        "GITHUB_REPOSITORY_OWNER_ID": original.OWNER_ID,
        "GITHUB_REF": BRANCH[provider],
        "GITHUB_REF_TYPE": "branch",
        "GITHUB_EVENT_NAME": "push",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_SHA": sha,
        "GITHUB_WORKFLOW_SHA": sha,
        "GITHUB_WORKFLOW_REF": f"{original.REPOSITORY}/{WORKFLOW_PATH}@{BRANCH[provider]}",
        "PUSH_BEFORE": BASE,
        "PUSH_AFTER": sha,
        "PUSH_FORCED": "false",
        "PUSH_CREATED": "false",
        "PUSH_DELETED": "false",
    }
    original.require(all(env.get(k) == v for k, v in exact.items())
                     and bool(re.fullmatch("[1-9][0-9]*", env.get("GITHUB_RUN_ID", "")))
                     and env.get("RUNNER_DEBUG", "0") != "1",
                     "Unauthorized original-parent claims-only workflow context")
    return provider, sha, env["GITHUB_RUN_ID"]


def validate_claims(claims: Mapping[str, Any], provider: str, sha: str, run_id: str) -> str:
    original.require(provider in ENVIRONMENT, "Invalid claims-only provider")
    target = ENVIRONMENT[provider]
    exact = {
        "iss": original.ISSUER,
        "aud": original.AUDIENCES[provider],
        "repository": original.REPOSITORY,
        "repository_id": original.REPOSITORY_ID,
        "repository_owner_id": original.OWNER_ID,
        "ref": BRANCH[provider],
        "ref_type": "branch",
        "event_name": "push",
        "environment": target,
        "workflow_ref": f"{original.REPOSITORY}/{WORKFLOW_PATH}@{BRANCH[provider]}",
        "workflow_sha": sha,
        "sha": sha,
        "run_id": run_id,
        "run_attempt": "1",
    }
    original.require(all(claims.get(k) == v for k, v in exact.items()),
                     "Unexpected protected claims-only token context")
    sub = claims.get("sub")
    allowed = {
        f"repo:{original.REPOSITORY}:environment:{target}",
        f"repo:manavgup@{original.OWNER_ID}/rag_modulo@{original.REPOSITORY_ID}:environment:{target}",
    }
    original.require(isinstance(sub, str) and sub in allowed,
                     "Unexpected subject; do not broaden trust")
    # The unmodified normal-main verifier must continue to reject this token.
    try:
        original.validate_claims(claims, provider)
    except original.PreflightError:
        pass
    else:
        raise original.PreflightError("Original main verifier unexpectedly accepted proof context")
    return sub


def run(env: Mapping[str, str]) -> None:
    provider, sha, run_id = exact_context(env)
    # Exact reviewed #855 TLS/no-redirect token reader; no cloud token exchange.
    claims = original.get_claims(provider, env)
    sub = validate_claims(claims, provider, sha, run_id)
    print("Actual protected claims-only provider:", provider)
    print("Issuer:", original.ISSUER)
    print("Audience:", original.AUDIENCES[provider])
    print("Subject:", sub)
    print("Repository:", original.REPOSITORY, "repository ID:", original.REPOSITORY_ID,
          "owner ID:", original.OWNER_ID)
    print("Ref:", BRANCH[provider])
    print("Verified exact workflow and commit SHA:", sha)
    print("Original #855 main verifier rejected this non-main token.")
    print("CLAIMS_ONLY_VERIFIED; NO cloud login, cloud role, resource or spend attempted.")


if __name__ == "__main__":
    try:
        run(os.environ)
    except original.PreflightError as exc:
        sys.exit(str(exc))
    except Exception:
        sys.exit("Claims-only verification failed; raw token and provider context omitted")
