"""Regression checks for credential-free manual cloud OIDC preflight."""

import importlib.util
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/cloud-oidc-preflight.yml"
SPEC = importlib.util.spec_from_file_location("cloud_oidc_preflight", ROOT / "scripts/cloud_oidc_preflight.py")
assert SPEC is not None and SPEC.loader is not None
preflight = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(preflight)


@pytest.fixture
def context() -> dict[str, str]:
    return {
        "GITHUB_REPOSITORY": "manavgup/rag_modulo",
        "GITHUB_REPOSITORY_ID": "796125713",
        "GITHUB_REPOSITORY_OWNER_ID": "22166641",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "PROVIDER": "aws",
        "MODE": "claims",
    }


def workflow() -> dict[str, Any]:
    # SafeLoader uses YAML 1.1; the trigger assertion handles boolean key True.
    return yaml.load(WORKFLOW.read_text(), Loader=yaml.SafeLoader)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("GITHUB_REPOSITORY", "not-owner/rag_modulo"),
        ("GITHUB_REPOSITORY_ID", "1"),
        ("GITHUB_REPOSITORY_OWNER_ID", "1"),
        ("GITHUB_REF", "refs/heads/untrusted"),
        ("GITHUB_REF", "refs/tags/main"),
        ("GITHUB_REF", "refs/pull/1/merge"),
        ("GITHUB_EVENT_NAME", "pull_request_target"),
        ("GITHUB_EVENT_NAME", "push"),
        ("PROVIDER", "other"),
        ("MODE", "apply"),
    ],
)
def test_real_guard_rejects_bad_dispatch(context: dict[str, str], key: str, bad: str) -> None:
    env = dict(os.environ, **context)
    run = workflow()["jobs"]["guard"]["steps"][0]["run"]
    result = subprocess.run(["bash", "-c", run], env=env, capture_output=True, check=False)
    assert result.returncode == 0
    env[key] = bad
    result = subprocess.run(["bash", "-c", run], env=env, capture_output=True, check=False)
    assert result.returncode != 0


def test_workflow_only_has_manual_dispatch_and_fixed_environments() -> None:
    wf = workflow()
    assert set(wf.get("on", wf.get(True))) == {"workflow_dispatch"}
    assert wf["permissions"] == {}
    jobs = wf["jobs"]
    assert set(jobs) == {"guard", "aws", "azure"}
    assert "permissions" not in jobs["guard"]
    for provider in ("aws", "azure"):
        job = jobs[provider]
        assert job["needs"] == "guard"
        assert job["environment"] == f"rag-cloud-smoke-{provider}"
        assert job["permissions"] == {"contents": "read", "id-token": "write"}
        condition = job["if"]
        for token in (
            "github.repository == 'manavgup/rag_modulo'",
            "github.repository_id == '796125713'",
            "github.repository_owner_id == '22166641'",
            "github.ref == 'refs/heads/main'",
            "github.event_name == 'workflow_dispatch'",
            f"inputs.provider == '{provider}'",
        ):
            assert token in condition
        steps = job["steps"]
        assert steps[0]["with"] == {"ref": "${{ github.sha }}", "persist-credentials": False}
        assert steps[1]["run"].endswith(f"claims {provider}")
        for step in steps[2:]:
            assert step["if"] == "inputs.mode == 'read-only'"
        for step in steps:
            if "uses" in step:
                pin = step["uses"].split("@")[1]
                assert len(pin) == 40 and all(c in "0123456789abcdef" for c in pin)
    assert "aws-access-key-id" not in WORKFLOW.read_text()
    assert "client-secret" not in WORKFLOW.read_text()


def valid_claims(provider: str, immutable: bool = False) -> dict[str, str]:
    target = f"rag-cloud-smoke-{provider}"
    prefix = "repo:manavgup@22166641/rag_modulo@796125713" if immutable else "repo:manavgup/rag_modulo"
    return {
        "sub": f"{prefix}:environment:{target}",
        "iss": "https://token.actions.githubusercontent.com",
        "aud": preflight.AUDIENCES[provider],
        "repository": "manavgup/rag_modulo",
        "repository_id": "796125713",
        "repository_owner_id": "22166641",
        "ref": "refs/heads/main",
        "event_name": "workflow_dispatch",
        "environment": target,
    }


@pytest.mark.parametrize("provider", ["aws", "azure"])
@pytest.mark.parametrize("immutable", [False, True])
def test_exact_subject_forms(provider: str, immutable: bool) -> None:
    claims = valid_claims(provider, immutable)
    assert preflight.validate_claims(claims, provider) == claims["sub"]
    assert preflight.validate_claims(claims, provider, claims["sub"]) == claims["sub"]
    different = valid_claims(provider, not immutable)
    with pytest.raises(preflight.PreflightError, match="measured"):
        preflight.validate_claims(different, provider, claims["sub"])


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("sub", "repo:manavgup/rag_modulo:ref:refs/heads/main"),
        ("sub", "repo:manavgup/rag_modulo:environment:*"),
        ("iss", "https://example.invalid"),
        ("aud", "api://AzureADTokenExchange"),
        ("repository", "fork/rag_modulo"),
        ("repository_id", "1"),
        ("repository_owner_id", "1"),
        ("ref", "refs/heads/feature"),
        ("event_name", "pull_request"),
        ("environment", "rag-cloud-smoke-azure"),
    ],
)
def test_reject_untrusted_claim(key: str, bad: str) -> None:
    claims = valid_claims("aws")
    claims[key] = bad
    with pytest.raises(preflight.PreflightError):
        preflight.validate_claims(claims, "aws")


def test_read_only_fails_without_measured_subject(context: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    context["MODE"] = "read-only"
    monkeypatch.setattr(preflight, "get_claims", lambda *_: valid_claims("aws"))
    with pytest.raises(preflight.PreflightError, match="measured"):
        preflight.main(["claims", "aws"], context)


def test_claim_mode_never_calls_cloud_cli(context: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: str) -> None:
        pytest.fail(f"Unexpected cloud call: {args[0]}")

    monkeypatch.setattr(preflight, "read_json", fail)
    with pytest.raises(preflight.PreflightError, match="not permitted"):
        preflight.main(["read-only", "aws"], context)


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://pipelines.actions.githubusercontent.com/token",
        "https://pipelines.actions.githubusercontent.com.evil.invalid/token",
        "https://user@pipelines.actions.githubusercontent.com/token",
        "https://pipelines.actions.githubusercontent.com/token?audience=other",
    ],
)
def test_reject_untrusted_token_endpoint(endpoint: str) -> None:
    with pytest.raises(preflight.PreflightError):
        preflight.get_claims(
            "aws", {"ACTIONS_ID_TOKEN_REQUEST_URL": endpoint, "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "test"}
        )


@pytest.fixture
def aws_config() -> dict[str, str]:
    return {
        "AWS_ACCOUNT_ID": "123456789012",
        "AWS_ROLE_ARN": "arn:aws:iam::123456789012:role/rag-modulo/rag-oidc-preflight",
    }


@pytest.fixture
def azure_config() -> dict[str, str]:
    return {
        "AZURE_CLIENT_ID": "00000000-0000-0000-0000-000000000001",
        "AZURE_TENANT_ID": "00000000-0000-0000-0000-000000000002",
        "AZURE_SUBSCRIPTION_ID": "00000000-0000-0000-0000-000000000003",
        "AZURE_TARGET_RESOURCE_GROUP": "rag-ephemeral-test01",
    }


@pytest.mark.parametrize("failure", ["wrong-account", "wrong-role", "insufficient-quota", "missing-size", None])
def test_aws_readonly_calls(
    aws_config: dict[str, str], failure: str | None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    responses = [
        {
            "Account": "123456789012",
            "Arn": "arn:aws:sts::123456789012:assumed-role/rag-oidc-preflight/rag-oidc-preflight-1",
        },
        {
            "InstanceTypeOfferings": [
                {"InstanceType": "m6a.2xlarge", "Location": "ca-central-1"},
                {"InstanceType": "m6a.4xlarge", "Location": "ca-central-1"},
            ]
        },
        {"Quota": {"QuotaCode": "L-1216C47A", "ServiceCode": "ec2", "Value": 16.0}},
    ]
    if failure == "wrong-account":
        responses[0]["Account"] = "000000000000"
    elif failure == "wrong-role":
        responses[0]["Arn"] = "arn:aws:sts::123456789012:assumed-role/admin/session"
    elif failure == "insufficient-quota":
        responses[2]["Quota"]["Value"] = 8
    elif failure == "missing-size":
        responses[1]["InstanceTypeOfferings"].pop()
    calls = []

    def read(*args: str) -> Any:
        calls.append(args)
        return responses[len(calls) - 1]

    monkeypatch.setattr(preflight, "read_json", read)
    if failure:
        with pytest.raises(preflight.PreflightError):
            preflight.preflight_aws(aws_config)
    else:
        preflight.preflight_aws(aws_config)
    expected = [
        ("aws", "sts", "get-caller-identity"),
        ("aws", "ec2", "describe-instance-type-offerings"),
        ("aws", "service-quotas", "get-service-quota"),
    ]
    assert [c[:3] for c in calls] == expected[: len(calls)]
    assert aws_config["AWS_ACCOUNT_ID"] not in capsys.readouterr().out


@pytest.mark.parametrize("failure", ["wrong-tenant", "wrong-principal", "wrong-group", "wrong-tag", "nonempty", None])
def test_azure_readonly_calls(
    azure_config: dict[str, str],
    failure: str | None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    responses: list[Any] = [
        {
            "id": azure_config["AZURE_SUBSCRIPTION_ID"],
            "tenantId": azure_config["AZURE_TENANT_ID"],
            "user": {"name": azure_config["AZURE_CLIENT_ID"], "type": "servicePrincipal"},
            "state": "Enabled",
        },
        {
            "id": f"/subscriptions/{azure_config['AZURE_SUBSCRIPTION_ID']}/resourceGroups/rag-ephemeral-test01",
            "location": "canadacentral",
            "tags": {"project": "rag-modulo", "purpose": "ephemeral-compose-smoke", "run_id": "test01"},
        },
        [],
    ]
    if failure == "wrong-tenant":
        responses[0]["tenantId"] = "different"
    elif failure == "wrong-principal":
        responses[0]["user"]["type"] = "user"
    elif failure == "wrong-group":
        responses[1]["id"] = "/subscriptions/other"
    elif failure == "wrong-tag":
        responses[1]["tags"]["project"] = "other"
    elif failure == "nonempty":
        responses[2].append({"id": "existing-resource"})
    calls = []

    def read(*args: str) -> Any:
        calls.append(args)
        return responses[len(calls) - 1]

    monkeypatch.setattr(preflight, "read_json", read)
    if failure:
        with pytest.raises(preflight.PreflightError):
            preflight.preflight_azure(azure_config)
    else:
        preflight.preflight_azure(azure_config)
    assert [c[:3] for c in calls] == [("az", "account", "show"), ("az", "group", "show"), ("az", "resource", "list")][
        : len(calls)
    ]
    assert azure_config["AZURE_SUBSCRIPTION_ID"] not in capsys.readouterr().out


def test_invalid_config_rejected(aws_config: dict[str, str], azure_config: dict[str, str]) -> None:
    aws_config["AWS_ROLE_ARN"] = "arn:aws:iam::123456789012:role/admin"
    azure_config["AZURE_TARGET_RESOURCE_GROUP"] = "production"
    with pytest.raises(preflight.PreflightError, match="Unexpected AWS role"):
        preflight.config("aws", aws_config)
    with pytest.raises(preflight.PreflightError, match="Unexpected Azure target group"):
        preflight.config("azure", azure_config)


def test_github_claim_inspection_uses_expected_audience_and_hides_token(
    context: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import base64
    import io
    import json

    claims = valid_claims("aws")
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    raw_token = f"example-header.{payload}.example-signature"
    response = io.BytesIO(json.dumps({"value": raw_token}).encode())

    class FakeOpener:
        def open(self, request: Any, timeout: int) -> Any:
            assert (
                request.full_url
                == "https://pipelines.actions.githubusercontent.com/token?api-version=2.0&audience=sts.amazonaws.com"
            )
            assert request.get_header("Authorization") == "Bearer fake-request-token"
            assert timeout == 15
            return response

    monkeypatch.setattr(preflight.urllib.request, "build_opener", lambda *_: FakeOpener())
    context.update(
        ACTIONS_ID_TOKEN_REQUEST_URL="https://pipelines.actions.githubusercontent.com/token?api-version=2.0",
        ACTIONS_ID_TOKEN_REQUEST_TOKEN="fake-request-token",
    )
    preflight.main(["claims", "aws"], context)
    output = capsys.readouterr().out
    assert claims["sub"] in output
    assert raw_token not in output
    assert "fake-request-token" not in output


def test_provider_cli_error_does_not_expose_response(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: Any, **kwargs: Any) -> None:
        raise subprocess.CalledProcessError(1, args, output="private-data", stderr="private-error")

    monkeypatch.setattr(preflight.subprocess, "run", fail)
    with pytest.raises(preflight.PreflightError, match="raw response omitted") as exc:
        preflight.read_json("aws", "sts", "get-caller-identity")
    assert "private" not in str(exc.value)
