"""Proof-only verification of actual measured claim and provider reads, all mocks."""

import importlib
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/cloud-oidc-readonly-proof.yml"
SHA = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture
def module(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return importlib.import_module("cloud_oidc_readonly_proof")


@pytest.fixture
def env(module: Any) -> dict[str, str]:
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
        "GITHUB_RUN_ID": "123",
        "EXPECTED_SHA": SHA,
        "PROVIDER": "aws",
        "PUSH_BEFORE": module.BASE,
        "PUSH_AFTER": SHA,
        "PUSH_FORCED": "false",
        "PUSH_CREATED": "false",
        "PUSH_DELETED": "false",
        "AWS_ACCOUNT_ID": "123456789012",
        "AWS_ROLE_ARN": "arn:aws:iam::123456789012:role/rag-modulo/rag-oidc-proof-647-readonly",
    }


def workflow() -> dict[str, Any]:
    return yaml.safe_load(WORKFLOW.read_text())


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("GITHUB_REPOSITORY", "fork/rag_modulo"),
        ("GITHUB_REF", "refs/heads/main"),
        ("GITHUB_EVENT_NAME", "pull_request_target"),
        ("PUSH_BEFORE", "0" * 40),
        ("PUSH_FORCED", "true"),
        ("PUSH_CREATED", "true"),
        ("GITHUB_RUN_ATTEMPT", "2"),
    ],
)
def test_real_push_guard(env: dict[str, str], key: str, bad: str) -> None:
    command = workflow()["jobs"]["guard"]["steps"][0]["run"]
    full = dict(os.environ, **env)
    assert subprocess.run(["bash", "-c", command], env=full, capture_output=True, check=False).returncode == 0
    full[key] = bad
    assert subprocess.run(["bash", "-c", command], env=full, capture_output=True, check=False).returncode != 0


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("EXPECTED_SHA", ""),
        ("GITHUB_WORKFLOW_SHA", "0" * 40),
        ("GITHUB_WORKFLOW_REF", "different"),
        ("GITHUB_REPOSITORY_ID", "1"),
        ("GITHUB_RUN_ATTEMPT", "2"),
    ],
)
def test_proof_context_rejects_before_token(
    module: Any, env: dict[str, str], key: str, bad: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    env[key] = bad
    monkeypatch.setattr(module.production, "get_claims", lambda *_: pytest.fail("Unexpected token request"))
    with pytest.raises(module.production.PreflightError):
        module.main(["claims"], env)


def valid_claims(module: Any, provider: str) -> dict[str, str]:
    target = f"rag-cloud-proof-{provider}"
    return {
        "iss": module.production.ISSUER,
        "aud": module.production.AUDIENCES[provider],
        "sub": f"repo:manavgup/rag_modulo:environment:{target}",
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
        "run_id": "123",
        "run_attempt": "1",
    }


@pytest.mark.parametrize("provider", ["aws", "azure"])
def test_real_measured_subject_formats(module: Any, env: dict[str, str], provider: str) -> None:
    module.validate_claims(valid_claims(module, provider), provider, env)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("sub", "repo:manavgup/rag_modulo:environment:*"),
        ("sub", "repo:manavgup/rag_modulo:environment:rag-cloud-smoke-aws"),
        ("sub", "repo:manavgup@22166641/rag_modulo@796125713:environment:rag-cloud-proof-aws"),
        ("sha", "0" * 40),
        ("environment", "rag-cloud-proof-azure"),
        ("event_name", "pull_request"),
        ("ref", "refs/heads/main"),
        ("workflow_sha", "0" * 40),
        ("aud", "api://AzureADTokenExchange"),
    ],
)
def test_wrong_claim_rejected(module: Any, env: dict[str, str], key: str, bad: str) -> None:
    claims = valid_claims(module, "aws")
    claims[key] = bad
    with pytest.raises(module.production.PreflightError):
        module.validate_claims(claims, "aws", env)


@pytest.mark.parametrize("failure", ["wrong-account", "FREE", "EXPIRED", "quota", "missing-size", None])
def test_aws_only_reads(
    module: Any,
    env: dict[str, str],
    failure: str | None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    responses = [
        {
            "Account": env["AWS_ACCOUNT_ID"],
            "Arn": f"arn:aws:sts::{env['AWS_ACCOUNT_ID']}:assumed-role/{module.AWS_ROLE}/rag-oidc-proof-647-123",
        },
        {"accountId": env["AWS_ACCOUNT_ID"], "accountPlanType": "PAID", "accountPlanStatus": "ACTIVE"},
        {
            "InstanceTypeOfferings": [
                {"InstanceType": "m6a.2xlarge", "Location": "ca-central-1"},
                {"InstanceType": "m6a.4xlarge", "Location": "ca-central-1"},
            ]
        },
        {"Quota": {"QuotaCode": "L-1216C47A", "ServiceCode": "ec2", "Value": 16}},
    ]
    if failure == "wrong-account":
        responses[0]["Account"] = "000000000000"
    elif failure == "FREE":
        responses[1]["accountPlanType"] = "FREE"
    elif failure == "EXPIRED":
        responses[1]["accountPlanStatus"] = "EXPIRED"
    elif failure == "quota":
        responses[3]["Quota"]["Value"] = 8
    elif failure == "missing-size":
        responses[2]["InstanceTypeOfferings"].pop()
    calls = []

    def read(*args: str) -> Any:
        calls.append(args)
        return responses[len(calls) - 1]

    monkeypatch.setattr(module.production, "read_json", read)
    if failure:
        with pytest.raises(module.production.PreflightError):
            module.read_aws(env)
    else:
        module.read_aws(env)
    assert [c[:3] for c in calls] == [
        ("aws", "sts", "get-caller-identity"),
        ("aws", "freetier", "get-account-plan-state"),
        ("aws", "ec2", "describe-instance-type-offerings"),
        ("aws", "service-quotas", "get-service-quota"),
    ][: len(calls)]
    if len(calls) > 1:
        assert calls[1][3:5] == ("--region", "us-east-1")
    out = capsys.readouterr().out
    assert env["AWS_ACCOUNT_ID"] not in out
    assert ("AWS OIDC authentication PASS" in out) == (failure != "wrong-account")
    if failure == "FREE":
        assert "DEPLOYMENT BLOCKED" in out


def test_azure_exact_group_config(module: Any, env: dict[str, str]) -> None:
    env.update(
        {
            "AZURE_CLIENT_ID": "00000000-0000-0000-0000-000000000001",
            "AZURE_TENANT_ID": "00000000-0000-0000-0000-000000000002",
            "AZURE_SUBSCRIPTION_ID": "00000000-0000-0000-0000-000000000003",
            "AZURE_TARGET_RESOURCE_GROUP": module.AZURE_GROUP,
        }
    )
    module.validate_config("azure", env)
    env["AZURE_TARGET_RESOURCE_GROUP"] = "rag-ephemeral-other"
    with pytest.raises(module.production.PreflightError):
        module.validate_config("azure", env)


def test_workflow_fixed_provider_envs_and_order() -> None:
    wf = workflow()
    assert wf.get("on", wf.get(True)) == {
        "push": {
            "branches": ["proof/cloud-oidc-e2e-647"],
            "paths": [".github/workflows/cloud-oidc-readonly-proof.yml"],
        }
    }
    assert wf["permissions"] == {}
    assert "permissions" not in wf["jobs"]["guard"]
    for provider in ("aws", "azure"):
        job = wf["jobs"][provider]
        assert job["environment"] == f"rag-cloud-proof-{provider}"
        assert job["needs"] == "guard"
        assert job["permissions"] == {"contents": "read", "id-token": "write"}
        steps = job["steps"]
        assert "EXPECTED_SHA" in steps[0]["run"]
        assert steps[2]["run"].endswith("provenance")
        assert steps[3]["run"].endswith("claims")
        assert steps[4]["run"].endswith("config")
        assert steps[6]["run"].endswith("read-only")
        assert all(len(step["uses"].split("@")[1]) == 40 for step in steps if "uses" in step)


@pytest.mark.parametrize(
    ("provider", "key", "value"),
    [
        ("aws", "APPROVED_AWS_ACCOUNT_ID", "123456789012"),
        ("azure", "APPROVED_SUBSCRIPTION_ID", "00000000-0000-0000-0000-000000000003"),
    ],
)
def test_bootstrap_preview_no_cloud_commands(provider: str, key: str, value: str, tmp_path: Path) -> None:
    # Put rejecting cloud CLIs first on PATH; previews must remain local.
    for cli in ("aws", "az"):
        script = tmp_path / cli
        script.write_text("#!/bin/sh\necho 'unexpected provider call' >&2\nexit 7\n")
        script.chmod(0o700)
    result = subprocess.run(
        ["bash", str(ROOT / f"deployment/oidc/proof-647/bootstrap-{provider}-readonly.sh"), "preview"],
        env=dict(os.environ, **{key: value}, PATH=str(tmp_path) + ":" + os.environ["PATH"]),
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "unexpected provider call" not in result.stderr
    assert f"repo:manavgup/rag_modulo:environment:rag-cloud-proof-{provider}" in result.stdout
    if provider == "aws":
        assert "NotAction" in result.stdout and "freetier:GetAccountPlanState" in result.stdout
        assert "UpgradeAccountPlan" not in result.stdout
    else:
        assert "Reader only" in result.stdout
