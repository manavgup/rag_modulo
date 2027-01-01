"""Verify exact-source AWS pilot contracts without cloud credentials."""

import importlib.util
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[3]


def _helper():
    path = ROOT / "cloud-e2e/scripts/candidate-compose.py"
    spec = importlib.util.spec_from_file_location("candidate_compose", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_candidate_compose_preserves_exact_images_without_overlays():
    source = (ROOT / "cloud-e2e/docker-compose.yml").read_text()
    result = yaml.safe_load(_helper().candidate_compose(source))
    original = yaml.safe_load(source)
    services = result["services"]
    assert services["backend"]["image"] == "${BACKEND_IMAGE:?}"
    assert "build" not in services["backend"]
    assert services["frontend"]["image"] == "${FRONTEND_IMAGE:?}"
    assert "volumes" not in services["frontend"]
    for name in ("embedding-server", "generation-server"):
        assert services[name]["image"] == "rag-modulo-cloud-e2e-models:local"
    for name in ("postgres", "minio", "milvus", "milvus-etcd"):
        assert services[name] == original["services"][name]
    assert services["backend"]["environment"] == original["services"]["backend"]["environment"]
    assert services["backend"]["ports"] == ["127.0.0.1:8000:8000"]
    assert services["frontend"]["ports"] == ["127.0.0.1:3000:8080"]


def test_candidate_compose_refuses_unexpected_trusted_shape():
    source = (ROOT / "cloud-e2e/docker-compose.yml").read_text()
    for changed in (
        source.replace("  backend:\n", "  app:\n"),
        source.replace("    build:\n", "    build_changed:\n"),
        source.replace(
            "./nginx.conf:/etc/nginx/conf.d/default.conf:ro", "./other.conf:/etc/nginx/conf.d/default.conf:ro"
        ),
    ):
        with pytest.raises(ValueError):
            _helper().candidate_compose(changed)


def test_default_and_candidate_workflow_contracts():
    workflow = yaml.safe_load((ROOT / ".github/workflows/cloud-e2e-acceptance.yml").read_text())
    events = workflow.get("on", workflow.get(True))
    assert events["workflow_dispatch"]["inputs"]["candidate_sha"]["default"] == ""
    jobs = workflow["jobs"]
    build = jobs["candidate-images"]
    assert build["permissions"] == {"contents": "read", "packages": "write"}
    assert "environment" not in build
    assert jobs["aws-e2e"]["needs"] == "candidate-images"
    assert "needs.candidate-images.result == 'success'" in jobs["aws-e2e"]["if"]
    assert "inputs.candidate_sha == ''" in jobs["azure-e2e"]["if"]
    assert jobs["aws-e2e"]["env"]["AWS_SHUTDOWN_MINUTES"].endswith("'150' || '0' }}")
    assert jobs["aws-e2e"]["steps"][1]["name"].startswith("Verify reviewed candidate build handoff")
    assert jobs["aws-e2e"]["steps"][2]["name"] == "Configure AWS credentials via OIDC"
    for step in build["steps"]:
        if step.get("uses", "").startswith("docker/build-push-action"):
            assert ":verification-" in step["with"]["tags"]
            assert step["with"]["push"] is True
    for script in ("provision.sh", "run-acceptance.sh"):
        subprocess.run(["bash", "-n", str(ROOT / "cloud-e2e/scripts" / script)], check=True)
