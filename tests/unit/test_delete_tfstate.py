"""Unit tests for cloud-e2e per-run Terraform state deletion (#874)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "cloud-e2e" / "scripts" / "delete-tfstate.sh"


@pytest.fixture(scope="module", autouse=True)
def require_host_tools() -> None:
    """Fail clearly when bash is missing; do not silently skip."""
    assert SCRIPT.is_file(), f"missing script: {SCRIPT}"
    assert shutil.which("bash"), "delete-tfstate regression tests require bash on PATH"


def make_stub(directory: Path, name: str, contents: str) -> None:
    """Create a controllable local stand-in for an external command."""
    stub = directory / name
    stub.write_text("#!/bin/bash\nset -eu\n" + contents)
    stub.chmod(0o755)


def run_script(tmp_path: Path, provider: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run delete-tfstate.sh with stubbed CLIs prepended to PATH."""
    full_env = dict(os.environ)
    full_env.update(env)
    full_env["PATH"] = f"{tmp_path}:{full_env.get('PATH', '')}"
    return subprocess.run(
        ["bash", str(SCRIPT), provider],
        cwd=tmp_path,
        env=full_env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_usage_without_provider() -> None:
    result = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, check=False)
    assert result.returncode == 2
    assert "Usage:" in result.stderr


def test_requires_run_id(tmp_path: Path) -> None:
    env = {"AWS_TFSTATE_BUCKET": "bucket"}
    env.pop("RUN_ID", None)
    # Clear inherited RUN_ID if present.
    full = dict(os.environ)
    full.update(env)
    full.pop("RUN_ID", None)
    result = subprocess.run(
        ["bash", str(SCRIPT), "aws"],
        cwd=tmp_path,
        env=full,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "RUN_ID" in result.stderr


@pytest.mark.parametrize(
    "not_found_message",
    [
        "An error occurred (404) when calling the HeadObject operation: Not Found",
        "An error occurred (NoSuchKey) when calling the HeadObject operation: The specified key does not exist.",
        "Not Found",
    ],
)
def test_aws_deletes_state_object_on_not_found(tmp_path: Path, not_found_message: str) -> None:
    log = tmp_path / "aws.log"
    make_stub(
        tmp_path,
        "aws",
        f"""
echo "$@" >> "{log}"
case "$1 $2" in
  "s3api delete-object") exit 0 ;;
  "s3api head-object")
    echo '{not_found_message}' >&2
    exit 255
    ;;
  *) exit 90 ;;
esac
""",
    )
    result = run_script(
        tmp_path,
        "aws",
        {"RUN_ID": "52278023523", "AWS_TFSTATE_BUCKET": "rag-modulo-tfstate-963649716063"},
    )
    assert result.returncode == 0, result.stderr
    assert "Deleted AWS per-run Terraform state object" in result.stdout
    logged = log.read_text()
    assert "delete-object" in logged
    assert "--bucket rag-modulo-tfstate-963649716063" in logged
    assert "--key e2e/52278023523/terraform.tfstate" in logged


def test_aws_fails_if_object_still_present(tmp_path: Path) -> None:
    make_stub(
        tmp_path,
        "aws",
        """
case "$1 $2" in
  "s3api delete-object") exit 0 ;;
  "s3api head-object") exit 0 ;;  # still present
  *) exit 90 ;;
esac
""",
    )
    result = run_script(
        tmp_path,
        "aws",
        {"RUN_ID": "run1", "AWS_TFSTATE_BUCKET": "bucket"},
    )
    assert result.returncode == 1
    assert "still exists" in result.stderr


def test_aws_fails_closed_on_access_denied_verification(tmp_path: Path) -> None:
    make_stub(
        tmp_path,
        "aws",
        """
case "$1 $2" in
  "s3api delete-object") exit 0 ;;
  "s3api head-object")
    echo 'An error occurred (AccessDenied) when calling the HeadObject operation: Access Denied' >&2
    exit 254
    ;;
  *) exit 90 ;;
esac
""",
    )
    result = run_script(
        tmp_path,
        "aws",
        {"RUN_ID": "run1", "AWS_TFSTATE_BUCKET": "bucket"},
    )
    assert result.returncode == 1
    assert "failed to verify AWS state object absence" in result.stderr
    assert "AccessDenied" in result.stderr


def test_aws_fails_closed_on_non_404_verification_error(tmp_path: Path) -> None:
    make_stub(
        tmp_path,
        "aws",
        """
case "$1 $2" in
  "s3api delete-object") exit 0 ;;
  "s3api head-object")
    echo 'Could not connect to the endpoint URL' >&2
    exit 255
    ;;
  *) exit 90 ;;
esac
""",
    )
    result = run_script(
        tmp_path,
        "aws",
        {"RUN_ID": "run1", "AWS_TFSTATE_BUCKET": "bucket"},
    )
    assert result.returncode == 1
    assert "failed to verify AWS state object absence" in result.stderr
    assert "Could not connect" in result.stderr


def test_azure_deletes_state_blob(tmp_path: Path) -> None:
    log = tmp_path / "az.log"
    make_stub(
        tmp_path,
        "az",
        f"""
echo "$@" >> "{log}"
# Track whether delete has been called.
STATE="{tmp_path}/deleted"
if [ "$1" = "storage" ] && [ "$2" = "blob" ] && [ "$3" = "exists" ]; then
  if [ -f "$STATE" ]; then
    echo false
  else
    echo true
  fi
  exit 0
fi
if [ "$1" = "storage" ] && [ "$2" = "blob" ] && [ "$3" = "delete" ]; then
  touch "$STATE"
  exit 0
fi
exit 90
""",
    )
    result = run_script(
        tmp_path,
        "azure",
        {
            "RUN_ID": "52278023523",
            "AZURE_STORAGE_ACCOUNT": "rage2etfstate8b3465af",
            "AZURE_STORAGE_KEY": "test-key",
        },
    )
    assert result.returncode == 0, result.stderr
    assert "Deleted Azure per-run Terraform state blob" in result.stdout
    logged = log.read_text()
    assert "storage blob delete" in logged
    assert "--name e2e/52278023523/terraform.tfstate" in logged
    assert "--account-key test-key" in logged
    assert "--container-name tfstate" in logged


def test_azure_idempotent_when_blob_absent(tmp_path: Path) -> None:
    make_stub(
        tmp_path,
        "az",
        """
if [ "$1" = "storage" ] && [ "$2" = "blob" ] && [ "$3" = "exists" ]; then
  echo false
  exit 0
fi
exit 90
""",
    )
    result = run_script(
        tmp_path,
        "azure",
        {"RUN_ID": "run1", "AZURE_STORAGE_ACCOUNT": "acct", "AZURE_STORAGE_KEY": "key"},
    )
    assert result.returncode == 0, result.stderr
    assert "already absent" in result.stdout


def test_azure_fails_closed_when_exists_errors_pre_delete(tmp_path: Path) -> None:
    make_stub(
        tmp_path,
        "az",
        """
if [ "$1" = "storage" ] && [ "$2" = "blob" ] && [ "$3" = "exists" ]; then
  echo 'ERROR: Unauthorized' >&2
  exit 1
fi
exit 90
""",
    )
    result = run_script(
        tmp_path,
        "azure",
        {"RUN_ID": "run1", "AZURE_STORAGE_ACCOUNT": "acct", "AZURE_STORAGE_KEY": "key"},
    )
    assert result.returncode == 1
    assert "az storage blob exists failed" in result.stderr
    assert "Unauthorized" in result.stderr


def test_azure_fails_closed_when_exists_errors_post_delete(tmp_path: Path) -> None:
    make_stub(
        tmp_path,
        "az",
        f"""
STATE="{tmp_path}/deleted"
if [ "$1" = "storage" ] && [ "$2" = "blob" ] && [ "$3" = "exists" ]; then
  if [ -f "$STATE" ]; then
    echo 'ERROR: RBAC permission denied' >&2
    exit 3
  fi
  echo true
  exit 0
fi
if [ "$1" = "storage" ] && [ "$2" = "blob" ] && [ "$3" = "delete" ]; then
  touch "$STATE"
  exit 0
fi
exit 90
""",
    )
    result = run_script(
        tmp_path,
        "azure",
        {"RUN_ID": "run1", "AZURE_STORAGE_ACCOUNT": "acct", "AZURE_STORAGE_KEY": "key"},
    )
    assert result.returncode == 1
    assert "az storage blob exists failed" in result.stderr
    assert "RBAC permission denied" in result.stderr


def test_azure_fails_closed_on_unexpected_exists_output(tmp_path: Path) -> None:
    make_stub(
        tmp_path,
        "az",
        """
if [ "$1" = "storage" ] && [ "$2" = "blob" ] && [ "$3" = "exists" ]; then
  echo maybe
  exit 0
fi
exit 90
""",
    )
    result = run_script(
        tmp_path,
        "azure",
        {"RUN_ID": "run1", "AZURE_STORAGE_ACCOUNT": "acct", "AZURE_STORAGE_KEY": "key"},
    )
    assert result.returncode == 1
    assert "unexpected az storage blob exists output" in result.stderr


def test_rejects_unknown_provider(tmp_path: Path) -> None:
    result = run_script(tmp_path, "gcp", {"RUN_ID": "run1"})
    assert result.returncode == 2
    assert "Unknown provider" in result.stderr


def test_workflow_gates_state_delete_on_verified_clean() -> None:
    """The workflow must only delete state after destroy + residual verification."""
    workflow = (ROOT / ".github" / "workflows" / "cloud-e2e-acceptance.yml").read_text()
    assert "delete-tfstate.sh aws" in workflow
    assert "delete-tfstate.sh azure" in workflow
    assert "steps.destroy.outcome == 'success'" in workflow
    assert "steps.verify.outputs.teardown_verified == 'true'" in workflow
    assert "steps.delete_state.outcome" in workflow
    # Shared backends must not be deleted by this step.
    delete_section_markers = workflow.count("Delete per-run Terraform state")
    assert delete_section_markers == 2
    assert "s3 rb" not in workflow
    assert "az storage account delete" not in workflow
