"""Unit tests for cloud-e2e before/after lifecycle inventory and SVG evidence diagram (#882)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
DIAGRAM_JS = ROOT / "cloud-e2e" / "scripts" / "lifecycle-diagram.js"
ARCHITECTURE_PY = ROOT / "cloud-e2e" / "scripts" / "lifecycle_architecture_diagram.py"
LOCKER_JS = ROOT / "cloud-e2e" / "scripts" / "generate-evidence-locker.js"
CAPTURE_SH = ROOT / "cloud-e2e" / "scripts" / "capture-lifecycle.sh"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
WORKFLOW = ROOT / ".github" / "workflows" / "cloud-e2e-acceptance.yml"


def _node(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["node", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=check,
    )


def _node_eval(script: str) -> dict:
    result = _node("-e", script)
    return json.loads(result.stdout)


def test_lifecycle_module_and_locker_exist() -> None:
    assert DIAGRAM_JS.is_file()
    assert ARCHITECTURE_PY.is_file()
    assert LOCKER_JS.is_file()
    assert CAPTURE_SH.is_file()
    assert CAPTURE_SH.stat().st_mode & 0o111


def test_parse_aws_terraform_inventory(tmp_path: Path) -> None:
    out = tmp_path / "lifecycle-before.json"
    _node(
        str(DIAGRAM_JS),
        "inventory",
        "--provider",
        "aws",
        "--region",
        "ca-central-1",
        "--run-id",
        "123456789012",
        "--tfstate-backend",
        "s3",
        "--tfstate-bucket",
        "rag-modulo-tfstate-963649716063",
        "--tfstate-key",
        "e2e/123456789012/terraform.tfstate",
        "--input",
        str(FIXTURES / "aws-terraform-show.json"),
        "--output",
        str(out),
    )
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["phase"] == "before_teardown"
    assert data["provider"] == "aws"
    assert data["region"] == "ca-central-1"
    assert data["summary"]["total"] == 13  # data sources excluded
    assert data["summary"]["by_category"]["compute"] == 1
    assert data["summary"]["by_category"]["networking"] == 6
    assert data["summary"]["by_category"]["security"] == 4
    assert data["summary"]["by_category"]["iam"] == 2
    assert data["tfstate"]["shared_backend_preserved"] is True
    assert data["tfstate"]["bucket"] == "rag-modulo-tfstate-963649716063"
    assert all(r["mode"] != "data" for r in data["resources"] if "mode" in r)
    assert any(r["type"] == "aws_instance" and r["category"] == "compute" for r in data["resources"])
    assert not any(r["type"] == "aws_ami" for r in data["resources"])


def test_parse_azure_terraform_inventory(tmp_path: Path) -> None:
    out = tmp_path / "lifecycle-before.json"
    _node(
        str(DIAGRAM_JS),
        "inventory",
        "--provider",
        "azure",
        "--region",
        "canadacentral",
        "--run-id",
        "123456789012",
        "--tfstate-backend",
        "azurerm",
        "--tfstate-storage-account",
        "rage2etfstate8b3465af",
        "--tfstate-container",
        "tfstate",
        "--tfstate-key",
        "e2e/123456789012/terraform.tfstate",
        "--input",
        str(FIXTURES / "azure-terraform-show.json"),
        "--output",
        str(out),
    )
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["provider"] == "azure"
    assert data["region"] == "canadacentral"
    assert data["summary"]["total"] == 9
    assert data["summary"]["by_category"]["compute"] == 1
    assert data["summary"]["by_category"]["networking"] == 4
    assert data["summary"]["by_category"]["security"] == 2
    assert data["summary"]["by_category"]["public_ip"] == 1
    assert data["summary"]["by_category"]["iam"] == 1
    assert data["tfstate"]["storage_account"] == "rage2etfstate8b3465af"
    assert data["tfstate"]["shared_backend_preserved"] is True
    assert not any(r["type"] == "azurerm_resource_group" for r in data["resources"])


def test_parse_post_teardown_clean_aws(tmp_path: Path) -> None:
    out = tmp_path / "lifecycle-after.json"
    _node(
        str(DIAGRAM_JS),
        "after",
        "--provider",
        "aws",
        "--region",
        "ca-central-1",
        "--run-id",
        "123456789012",
        "--teardown",
        str(FIXTURES / "aws-teardown-clean.json"),
        "--destroy-outcome",
        "success",
        "--teardown-verified",
        "true",
        "--tfstate-deleted",
        "true",
        "--tfstate-key",
        "e2e/123456789012/terraform.tfstate",
        "--tfstate-shared-backend",
        "s3://rag-modulo-tfstate-963649716063",
        "--output",
        str(out),
    )
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["phase"] == "after_teardown"
    assert data["teardown_status"] == "verified_clean"
    assert data["residual_resources"]["count"] == 0
    assert data["tfstate"]["deleted"] is True
    assert data["tfstate"]["shared_backend_preserved"] is True
    assert data["clean"] is True


def test_parse_post_teardown_residual_aws(tmp_path: Path) -> None:
    out = tmp_path / "lifecycle-after.json"
    _node(
        str(DIAGRAM_JS),
        "after",
        "--provider",
        "aws",
        "--teardown",
        str(FIXTURES / "aws-teardown-residual.json"),
        "--destroy-outcome",
        "success",
        "--teardown-verified",
        "false",
        "--tfstate-deleted",
        "false",
        "--output",
        str(out),
    )
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["teardown_status"] == "residual_resources_found"
    assert data["residual_resources"]["count"] == 3  # 1 instance + 2 volumes
    assert data["clean"] is False
    assert data["tfstate"]["deleted"] is False


def test_parse_post_teardown_clean_azure(tmp_path: Path) -> None:
    out = tmp_path / "lifecycle-after.json"
    _node(
        str(DIAGRAM_JS),
        "after",
        "--provider",
        "azure",
        "--region",
        "canadacentral",
        "--teardown",
        str(FIXTURES / "azure-teardown-clean.json"),
        "--destroy-outcome",
        "success",
        "--teardown-verified",
        "true",
        "--tfstate-deleted",
        "true",
        "--output",
        str(out),
    )
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["provider"] == "azure"
    assert data["teardown_status"] == "verified_clean"
    assert data["residual_resources"]["count"] == 0
    assert data["clean"] is True


def test_svg_clean_teardown_contains_badges(tmp_path: Path) -> None:
    before = tmp_path / "before.json"
    after = tmp_path / "after.json"
    svg_path = tmp_path / "diagram.svg"
    _node(
        str(DIAGRAM_JS),
        "inventory",
        "--provider",
        "aws",
        "--region",
        "ca-central-1",
        "--run-id",
        "runA",
        "--input",
        str(FIXTURES / "aws-terraform-show.json"),
        "--output",
        str(before),
    )
    _node(
        str(DIAGRAM_JS),
        "after",
        "--provider",
        "aws",
        "--region",
        "ca-central-1",
        "--run-id",
        "runA",
        "--teardown",
        str(FIXTURES / "aws-teardown-clean.json"),
        "--destroy-outcome",
        "success",
        "--teardown-verified",
        "true",
        "--tfstate-deleted",
        "true",
        "--output",
        str(after),
    )
    _node(str(DIAGRAM_JS), "svg", "--before", str(before), "--after", str(after), "--output", str(svg_path))
    svg = svg_path.read_text(encoding="utf-8")
    assert svg.startswith("<svg")
    assert "http://www.w3.org/2000/svg" in svg
    assert "Provisioned (Before Teardown)" in svg
    assert "Post-Teardown (After Teardown)" in svg
    assert "0 remaining" in svg
    assert "tfstate deleted" in svg
    assert "shared backend preserved" in svg
    assert "Verified clean teardown" in svg
    assert "#0f62fe" in svg or "#198038" in svg  # Carbon palette
    assert "cdn." not in svg.lower()
    assert "<script" not in svg.lower()


def test_svg_residual_failure_uses_alert_styling(tmp_path: Path) -> None:
    before = tmp_path / "before.json"
    after = tmp_path / "after.json"
    _node(
        str(DIAGRAM_JS),
        "inventory",
        "--provider",
        "aws",
        "--input",
        str(FIXTURES / "aws-terraform-show.json"),
        "--output",
        str(before),
    )
    _node(
        str(DIAGRAM_JS),
        "after",
        "--provider",
        "aws",
        "--teardown",
        str(FIXTURES / "aws-teardown-residual.json"),
        "--destroy-outcome",
        "failure",
        "--teardown-verified",
        "false",
        "--tfstate-deleted",
        "false",
        "--output",
        str(after),
    )
    result = _node(str(DIAGRAM_JS), "svg", "--before", str(before), "--after", str(after))
    svg = result.stdout
    assert "ALERT" in svg or "residual" in svg.lower() or "Teardown incomplete" in svg
    assert "#da1e28" in svg  # Carbon red
    assert "destroy failed" in svg or "NOT deleted" in svg or "residual" in svg.lower()


def test_svg_handles_missing_lifecycle_gracefully() -> None:
    script = f"""
const {{ renderLifecycleSvg, renderLifecycleSection }} = require({json.dumps(str(DIAGRAM_JS))});
const emptySvg = renderLifecycleSvg(null, null);
const section = renderLifecycleSection('aws', null, null);
process.stdout.write(JSON.stringify({{ emptySvg, section }}));
"""
    payload = _node_eval(script)
    assert payload["emptySvg"] == ""
    assert "No before/after inventory" in payload["section"]
    assert "legacy" in payload["section"].lower() or "skipped" in payload["section"].lower()


def _has_graphviz() -> bool:
    return shutil.which("dot") is not None


def test_architecture_diagram_renders_aws_fixture(tmp_path: Path) -> None:
    if not _has_graphviz():
        pytest.skip("graphviz dot not installed")
    try:
        __import__("diagrams")
    except ImportError:
        pytest.skip("diagrams package not installed")

    before = tmp_path / "before.json"
    after = tmp_path / "after.json"
    _node(
        str(DIAGRAM_JS),
        "inventory",
        "--provider",
        "aws",
        "--region",
        "ca-central-1",
        "--run-id",
        "arch-run",
        "--input",
        str(FIXTURES / "aws-terraform-show.json"),
        "--output",
        str(before),
    )
    _node(
        str(DIAGRAM_JS),
        "after",
        "--provider",
        "aws",
        "--teardown",
        str(FIXTURES / "aws-teardown-clean.json"),
        "--destroy-outcome",
        "success",
        "--teardown-verified",
        "true",
        "--tfstate-deleted",
        "true",
        "--output",
        str(after),
    )
    out = tmp_path / "aws-arch.png"
    result = subprocess.run(
        [
            sys.executable,
            str(ARCHITECTURE_PY),
            "--provider",
            "aws",
            "--before",
            str(before),
            "--after",
            str(after),
            "--output",
            str(out),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert out.is_file() and out.stat().st_size > 10_000


def test_architecture_diagram_renders_azure_fixture(tmp_path: Path) -> None:
    if not _has_graphviz():
        pytest.skip("graphviz dot not installed")
    try:
        __import__("diagrams")
    except ImportError:
        pytest.skip("diagrams package not installed")

    before = tmp_path / "before.json"
    after = tmp_path / "after.json"
    _node(
        str(DIAGRAM_JS),
        "inventory",
        "--provider",
        "azure",
        "--region",
        "canadacentral",
        "--input",
        str(FIXTURES / "azure-terraform-show.json"),
        "--output",
        str(before),
    )
    _node(
        str(DIAGRAM_JS),
        "after",
        "--provider",
        "azure",
        "--teardown",
        str(FIXTURES / "azure-teardown-clean.json"),
        "--destroy-outcome",
        "success",
        "--teardown-verified",
        "true",
        "--tfstate-deleted",
        "true",
        "--output",
        str(after),
    )
    out = tmp_path / "azure-arch.png"
    result = subprocess.run(
        [
            sys.executable,
            str(ARCHITECTURE_PY),
            "--provider",
            "azure",
            "--before",
            str(before),
            "--after",
            str(after),
            "--output",
            str(out),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert out.is_file() and out.stat().st_size > 5_000


def test_evidence_locker_embeds_lifecycle_svg(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    aws_dir = evidence_root / "aws"
    azure_dir = evidence_root / "azure"
    aws_dir.mkdir(parents=True)
    azure_dir.mkdir(parents=True)

    # Minimal evidence so provider sections render fully enough for the diagram.
    for provider, region, teardown_fixture, show_fixture in (
        ("aws", "ca-central-1", "aws-teardown-clean.json", "aws-terraform-show.json"),
        ("azure", "canadacentral", "azure-teardown-clean.json", "azure-terraform-show.json"),
    ):
        target = evidence_root / provider
        before = target / "lifecycle-before.json"
        after = target / "lifecycle-after.json"
        _node(
            str(DIAGRAM_JS),
            "inventory",
            "--provider",
            provider,
            "--region",
            region,
            "--run-id",
            "embed-run",
            "--input",
            str(FIXTURES / show_fixture),
            "--output",
            str(before),
        )
        _node(
            str(DIAGRAM_JS),
            "after",
            "--provider",
            provider,
            "--region",
            region,
            "--run-id",
            "embed-run",
            "--teardown",
            str(FIXTURES / teardown_fixture),
            "--destroy-outcome",
            "success",
            "--teardown-verified",
            "true",
            "--tfstate-deleted",
            "true",
            "--output",
            str(after),
        )
        (target / "evidence.json").write_text(
            json.dumps(
                {
                    "metadata": {"run_id": "embed-run", "github_sha": "abc123", "cloud_provider": provider},
                    "provisioning": {"status": "success", "resources": {}},
                    "acceptance": {"overall_status": "PASSED", "step_outcome": "success"},
                    "teardown": {"status": "verified_clean", "destroy_outcome": "success"},
                }
            ),
            encoding="utf-8",
        )

    out = evidence_root / "evidence-locker.html"
    script = f"""
const {{ generateEvidenceLocker }} = require({json.dumps(str(LOCKER_JS))});
const result = generateEvidenceLocker({{
  evidenceRoot: {json.dumps(str(evidence_root))},
  outputPath: {json.dumps(str(out))},
  awsStatus: 'success',
  azureStatus: 'success',
  runId: 'embed-run',
  githubSha: 'abc123deadbeef',
  githubRef: 'refs/heads/main',
  generatedAt: '2026-12-28T00:00:00.000Z',
  manifest: [],
  skipArchitectureRender: true,
}});
process.stdout.write(JSON.stringify({{
  outputPath: result.outputPath,
  awsLifecycle: Boolean(result.providers[0].lifecycleBefore),
  azureLifecycle: Boolean(result.providers[1].lifecycleBefore),
}}));
"""
    meta = _node_eval(script)
    assert meta["awsLifecycle"] is True
    assert meta["azureLifecycle"] is True
    html = out.read_text(encoding="utf-8")
    assert "Cloud Resource Architecture (Provisioned → Teardown)" in html
    assert html.count("<svg") >= 2
    assert "AWS Resource Lifecycle" in html
    assert "AZURE Resource Lifecycle" in html
    assert 'href="#aws-lifecycle"' in html
    assert 'href="#azure-lifecycle"' in html
    assert "cdn.jsdelivr" not in html
    assert "googleapis.com" not in html
    assert "0 remaining" in html
    assert "shared backend preserved" in html
    assert "lifecycle-diagram" in html


def test_evidence_locker_legacy_run_without_lifecycle(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    aws_dir = evidence_root / "aws"
    aws_dir.mkdir(parents=True)
    (evidence_root / "azure").mkdir(parents=True)
    (aws_dir / "evidence.json").write_text(
        json.dumps(
            {
                "metadata": {"run_id": "legacy", "github_sha": "abc", "cloud_provider": "aws"},
                "acceptance": {"overall_status": "PASSED"},
                "teardown": {"status": "verified_clean"},
            }
        ),
        encoding="utf-8",
    )
    out = evidence_root / "evidence-locker.html"
    script = f"""
const {{ generateEvidenceLocker }} = require({json.dumps(str(LOCKER_JS))});
generateEvidenceLocker({{
  evidenceRoot: {json.dumps(str(evidence_root))},
  outputPath: {json.dumps(str(out))},
  awsStatus: 'success',
  azureStatus: 'skipped',
  runId: 'legacy',
  githubSha: 'abc',
  githubRef: 'refs/heads/main',
  manifest: [],
}});
"""
    _node("-e", script)
    html = out.read_text(encoding="utf-8")
    assert "No before/after inventory was captured" in html
    assert html.count("<svg") == 0


def test_workflow_wires_lifecycle_capture_and_tfstate_cleanup() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "graphviz" in text
    assert "pip install diagrams" in text
    assert "capture-lifecycle.sh before aws" in text
    assert "capture-lifecycle.sh after aws" in text
    assert "capture-lifecycle.sh before azure" in text
    assert "capture-lifecycle.sh after azure" in text
    # #877 fail-closed delete-tfstate.sh remains the single per-run cleanup step.
    assert "delete-tfstate.sh aws" in text
    assert "delete-tfstate.sh azure" in text
    assert text.count("Delete per-run Terraform state") == 2
    assert "aws s3 rm" not in text
    assert "az storage blob delete" not in text  # deletion lives in delete-tfstate.sh only
    assert "TFSTATE_DELETED: ${{ steps.delete_state.outcome == 'success' }}" in text
    assert "lifecycle-before.json" not in text  # produced by script, not hardcoded path-only
    assert "AWS_TFSTATE_BUCKET" in text


def test_categorize_type_mapping() -> None:
    script = f"""
const {{ categorizeType }} = require({json.dumps(str(DIAGRAM_JS))});
process.stdout.write(JSON.stringify({{
  aws_instance: categorizeType('aws_instance'),
  aws_vpc: categorizeType('aws_vpc'),
  aws_security_group: categorizeType('aws_security_group'),
  aws_eip: categorizeType('aws_eip'),
  aws_key_pair: categorizeType('aws_key_pair'),
  azurerm_linux_virtual_machine: categorizeType('azurerm_linux_virtual_machine'),
  azurerm_public_ip: categorizeType('azurerm_public_ip'),
  azurerm_network_security_group: categorizeType('azurerm_network_security_group'),
  tls_private_key: categorizeType('tls_private_key'),
  unknown_thing: categorizeType('unknown_thing'),
}}));
"""
    mapping = _node_eval(script)
    assert mapping["aws_instance"] == "compute"
    assert mapping["aws_vpc"] == "networking"
    assert mapping["aws_security_group"] == "security"
    assert mapping["aws_eip"] == "public_ip"
    assert mapping["aws_key_pair"] == "iam"
    assert mapping["azurerm_linux_virtual_machine"] == "compute"
    assert mapping["azurerm_public_ip"] == "public_ip"
    assert mapping["azurerm_network_security_group"] == "security"
    assert mapping["tls_private_key"] == "iam"
    assert mapping["unknown_thing"] == "other"


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash required")
def test_capture_lifecycle_after_from_env(tmp_path: Path) -> None:
    evidence_dir = tmp_path / "evidence" / "aws"
    evidence_dir.mkdir(parents=True)
    shutil.copy(FIXTURES / "aws-teardown-clean.json", evidence_dir / "teardown.json")
    env = {
        **dict(**{k: v for k, v in __import__("os").environ.items()}),
        "RUN_ID": "capture-test",
        "EVIDENCE_DIR": str(evidence_dir),
        "DESTROY_OUTCOME": "success",
        "TEARDOWN_VERIFIED": "true",
        "TFSTATE_DELETED": "true",
        "AWS_TFSTATE_BUCKET": "rag-modulo-tfstate-963649716063",
        "AWS_REGION": "ca-central-1",
    }
    result = subprocess.run(
        ["bash", str(CAPTURE_SH), "after", "aws"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    after = json.loads((evidence_dir / "lifecycle-after.json").read_text(encoding="utf-8"))
    assert after["clean"] is True
    assert after["tfstate"]["deleted"] is True


def test_single_provider_svg_still_renders(tmp_path: Path) -> None:
    before = tmp_path / "before.json"
    after = tmp_path / "after.json"
    _node(
        str(DIAGRAM_JS),
        "inventory",
        "--provider",
        "azure",
        "--region",
        "canadacentral",
        "--input",
        str(FIXTURES / "azure-terraform-show.json"),
        "--output",
        str(before),
    )
    _node(
        str(DIAGRAM_JS),
        "after",
        "--provider",
        "azure",
        "--teardown",
        str(FIXTURES / "azure-teardown-clean.json"),
        "--destroy-outcome",
        "success",
        "--teardown-verified",
        "true",
        "--tfstate-deleted",
        "true",
        "--output",
        str(after),
    )
    svg = _node(str(DIAGRAM_JS), "svg", "--before", str(before), "--after", str(after)).stdout
    assert "AZURE Resource Lifecycle" in svg
    assert "canadacentral" in svg
    assert "Public IP" in svg


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
