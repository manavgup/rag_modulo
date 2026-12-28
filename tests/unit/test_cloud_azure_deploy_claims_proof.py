"""Proof-only tests; never merge these into production #855."""

import importlib
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/cloud-azure-deploy-claims-proof.yml"
SHA = "0123456789abcdef0123456789abcdef01234567"
BASE = "330dba480fc60446bfc991aa1ed2afab2eb76941"


@pytest.fixture
def module(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return importlib.import_module("cloud_azure_deploy_claims_proof")


@pytest.fixture
def context(module: Any) -> dict[str, str]:
    return {
        "GITHUB_REPOSITORY": "manavgup/rag_modulo",
        "GITHUB_REPOSITORY_ID": "796125713",
        "GITHUB_REPOSITORY_OWNER_ID": "22166641",
        "GITHUB_REF": module.BRANCH_REF,
        "GITHUB_REF_TYPE": "branch",
        "GITHUB_EVENT_NAME": "push",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_WORKFLOW_REF": module.WORKFLOW_REF,
        "GITHUB_SHA": SHA,
        "GITHUB_WORKFLOW_SHA": SHA,
        "GITHUB_RUN_ID": "123456",
        "EXPECTED_SHA": SHA,
        "PROVIDER": "azure",
        "PUSH_BEFORE": BASE,
        "PUSH_AFTER": SHA,
        "PUSH_FORCED": "false",
        "PUSH_CREATED": "false",
        "PUSH_DELETED": "false",
    }


def workflow() -> dict[str, Any]:
    return yaml.safe_load(WORKFLOW.read_text())


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("GITHUB_REPOSITORY", "fork/rag_modulo"),
        ("GITHUB_REPOSITORY_ID", "1"),
        ("GITHUB_REPOSITORY_OWNER_ID", "1"),
        ("GITHUB_REF", "refs/heads/main"),
        ("GITHUB_REF", "refs/tags/proof/cloud-azure-deploy-647"),
        ("GITHUB_EVENT_NAME", "pull_request_target"),
        ("GITHUB_RUN_ATTEMPT", "2"),
        ("PUSH_BEFORE", "0" * 40),
        ("PUSH_AFTER", "1" * 40),
        ("PUSH_FORCED", "true"),
        ("PUSH_CREATED", "true"),
        ("PUSH_DELETED", "true"),
    ],
)
def test_actual_push_guard(context: dict[str, str], key: str, bad: str) -> None:
    env = dict(os.environ, **context)
    command = workflow()["jobs"]["guard"]["steps"][0]["run"]
    assert subprocess.run(["bash", "-c", command], env=env, capture_output=True, check=False).returncode == 0
    env[key] = bad
    assert subprocess.run(["bash", "-c", command], env=env, capture_output=True, check=False).returncode != 0


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("EXPECTED_SHA", ""),
        ("EXPECTED_SHA", "5" * 40),
        ("GITHUB_SHA", "5" * 40),
        ("GITHUB_WORKFLOW_SHA", "5" * 40),
        ("GITHUB_WORKFLOW_REF", "different"),
        ("GITHUB_RUN_ATTEMPT", "2"),
        ("PROVIDER", "other"),
        ("PROVIDER", "aws"),
        ("GITHUB_REF_TYPE", "tag"),
        ("GITHUB_REF", "refs/heads/main"),
    ],
)
def test_reject_before_requesting_token(
    module: Any, context: dict[str, str], key: str, bad: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    context[key] = bad
    monkeypatch.setattr(module.production, "get_claims", lambda *_: pytest.fail("Unexpected token request"))
    with pytest.raises(module.production.PreflightError):
        module.main(context)


def claims(module: Any, provider: str, immutable: bool = False) -> dict[str, str]:
    prefix = "repo:manavgup@22166641/rag_modulo@796125713" if immutable else "repo:manavgup/rag_modulo"
    target = "rag-cloud-deploy-azure-647"
    return {
        "iss": module.production.ISSUER,
        "aud": module.production.AUDIENCES[provider],
        "repository": "manavgup/rag_modulo",
        "repository_id": "796125713",
        "repository_owner_id": "22166641",
        "ref": module.BRANCH_REF,
        "ref_type": "branch",
        "event_name": "push",
        "environment": target,
        "workflow_ref": module.WORKFLOW_REF,
        "workflow_sha": SHA,
        "sha": SHA,
        "run_id": "123456",
        "run_attempt": "1",
        "sub": f"{prefix}:environment:{target}",
    }


@pytest.mark.parametrize("provider", ["azure"])
@pytest.mark.parametrize("immutable", [False, True])
def test_proof_claims_production_verifier_rejects(module: Any, provider: str, immutable: bool) -> None:
    valid = claims(module, provider, immutable)
    assert module.validate_proof_claims(valid, provider, SHA, "123456") == valid["sub"]
    with pytest.raises(module.production.PreflightError):
        module.production.validate_claims(valid, provider)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("ref", "refs/heads/main"),
        ("repository", "fork/rag_modulo"),
        ("repository_id", "1"),
        ("repository_owner_id", "1"),
        ("event_name", "pull_request"),
        ("environment", "rag-cloud-smoke-aws"),
        ("environment", "rag-cloud-proof-azure"),
        ("environment", "rag-cloud-smoke-azure"),
        ("sub", "repo:manavgup/rag_modulo:environment:rag-cloud-smoke-aws"),
        ("sub", "repo:manavgup/rag_modulo:environment:*"),
        ("aud", "sts.amazonaws.com"),
        ("sha", "5" * 40),
        ("workflow_sha", "5" * 40),
        ("workflow_ref", "different"),
        ("run_id", "different"),
        ("run_attempt", "2"),
    ],
)
def test_actual_proof_claim_rejection(module: Any, key: str, bad: str) -> None:
    invalid = claims(module, "azure")
    invalid[key] = bad
    with pytest.raises(module.production.PreflightError):
        module.validate_proof_claims(invalid, "azure", SHA, "123456")


def test_workflow_scope_only() -> None:
    wf = workflow()
    assert wf.get("on", wf.get(True)) == {
        "push": {
            "branches": ["proof/cloud-azure-deploy-647"],
            "paths": [".github/workflows/cloud-azure-deploy-claims-proof.yml"],
        },
    }
    assert wf["permissions"] == {}
    assert "permissions" not in wf["jobs"]["guard"]
    job = wf["jobs"]["claims"]
    assert job["permissions"] == {"contents": "read", "id-token": "write"}
    assert job["environment"] == "rag-cloud-deploy-azure-647"
    assert "strategy" not in job
    assert all("secrets." not in str(step) for step in job["steps"])
    assert [step["uses"] for step in job["steps"] if "uses" in step] == [
        "actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09"
    ]
