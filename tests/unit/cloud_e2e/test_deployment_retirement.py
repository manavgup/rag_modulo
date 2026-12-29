"""Regression guard for retired deployment paths without touching either cloud."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/deploy_complete_app.yml",
        ".github/workflows/deploy_code_engine.yml",
        ".github/workflows/teardown_code_engine.yml",
        "Dockerfile.codeengine",
        "deployment/terraform/environments/ibm",
        "deployment/terraform/modules/ibm-cloud",
        "deployment/terraform/roks-deployment",
        "deployment/terraform/backend.tf",
        "deployment/ansible/inventories/ibm",
        "deployment/ansible/playbooks/deploy-rag-modulo.yml",
        "deployment/ansible/playbooks/deploy-roks-milvus-operator.yml",
    ],
)
def test_deployment_only_legacy_paths_are_gone(path: str) -> None:
    """The old provider-specific files cannot return unnoticed."""
    assert not (ROOT / path).exists()


def test_shared_deploy_targets_and_security_workflows_remain() -> None:
    """Local, build/publish, and security entry points stay present."""
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    for target in (
        "local-dev-infra",
        "build-cloud-backend",
        "build-cloud-frontend",
        "push-all",
        "k8s-deploy-app",
        "k8s-status",
    ):
        assert re.search(rf"^{target}:", makefile, re.MULTILINE)
    assert not re.search(r"^deploy-roks-\w+:", makefile, re.MULTILINE)
    for workflow in ("02-security.yml", "03-build-secure.yml", "publish.yml", "cloud-e2e-acceptance.yml"):
        assert (ROOT / ".github" / "workflows" / workflow).is_file()


def test_cloud_validation_is_credential_free_and_plan_only() -> None:
    """The replacement workflow does not initialize cloud state or deploy."""
    path = ROOT / ".github" / "workflows" / "terraform-ansible-validation.yml"
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert config["permissions"] == {"contents": "read"}
    job = config["jobs"]["terraform-validation"]
    assert job["strategy"]["matrix"]["provider"] == ["aws", "azure"]
    commands = [step["run"] for step in job["steps"] if "run" in step]
    assert "terraform init -backend=false -input=false" in commands
    assert "terraform validate" in commands
    assert "terraform test" in commands
    assert all("terraform apply" not in command and "terraform destroy" not in command for command in commands)
    for provider, tf_name in (("aws", "aws"), ("azure", "azurerm")):
        root = ROOT / "cloud-e2e" / "terraform" / provider
        plan = (root / "tests" / "offline_plan.tftest.hcl").read_text(encoding="utf-8")
        assert f'mock_provider "{tf_name}"' in plan
        assert 'mock_provider "tls"' in plan
        assert "command = plan" in plan


def test_helm_defaults_no_longer_point_to_legacy_cloud() -> None:
    """Generic defaults preserve backup support without an IBM endpoint."""
    path = ROOT / "deployment" / "helm" / "rag-modulo" / "values.yaml"
    values = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert values["cloud"]["provider"] == "generic"
    assert "ibm" not in values["cloud"]
    assert values["postgresql"]["cluster"]["storage"]["storageClass"] == ""
    assert values["postgresql"]["cluster"]["backup"]["enabled"] is True
    assert values["postgresql"]["cluster"]["backup"]["barmanObjectStore"]["endpointURL"] == ""
