"""Exercise the optional Codespace smoke without provisioning or contacting GitHub."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SHA = "a" * 40


@pytest.fixture(scope="module", autouse=True)
def require_host_tools() -> None:
    """Fail clearly on an incomplete development setup; do not silently skip tests."""
    for command in ("bash", "jq"):
        assert shutil.which(command), f"Codespace smoke regression tests require {command} on PATH"


def make_stub(directory: Path, name: str, contents: str) -> None:
    """Create a controllable local stand-in for an external command."""
    stub = directory / name
    stub.write_text("#!/bin/bash\nset -eu\n" + contents)
    stub.chmod(0o755)


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("missing-token", 1),
        ("list-error", 1),
        ("missing-space", 1),
        ("stopped-space", 1),
        ("ssh-error", 1),
        ("ssh-noop", 1),
        ("ssh-failure-after-marker", 1),
        ("success", 0),
    ],
)
def test_codespace_workflow_entrypoint(tmp_path: Path, mode: str, expected: int) -> None:
    # Execute the exact workflow script with a local fake gh executable.
    # No real Codespace, token, SSH connection or cloud resource is used.
    (tmp_path / "scripts").mkdir()
    for script in ("check_codespace_runtime.sh", "codespace-runtime-probes.sh"):
        (tmp_path / "scripts" / script).write_text((ROOT / "scripts" / script).read_text())
    make_stub(
        tmp_path,
        "gh",
        """
case "$2" in
  list)
    case "$MODE" in
      list-error) exit 1 ;;
      missing-space) echo '[]' ;;
      stopped-space) echo '[{"name":"test-space","state":"Shutdown"}]' ;;
      *) echo '[{"name":"test-space","state":"Available"}]' ;;
    esac ;;
  ssh)
    cat >/dev/null
    case "$MODE" in
      ssh-error) exit 3 ;;
      ssh-noop) exit 0 ;;
      ssh-failure-after-marker) echo "CODESPACE_RUNTIME_SMOKE_OK=$GITHUB_SHA"; exit 4 ;;
      *) echo "CODESPACE_RUNTIME_SMOKE_OK=$GITHUB_SHA" ;;
    esac ;;
  *) exit 90 ;;
esac
""",
    )
    env = dict(
        os.environ,
        PATH=f"{tmp_path}:{os.environ.get('PATH', '')}",
        MODE=mode,
        GITHUB_SHA=SHA,
        GITHUB_REPOSITORY="manavgup/rag_modulo",
        CODESPACE_NAME="test-space",
        GH_TOKEN="" if mode == "missing-token" else "fixture-token",
    )
    result = subprocess.run(
        ["bash", "scripts/check_codespace_runtime.sh"], cwd=tmp_path, env=env, capture_output=True, check=False
    )
    assert (result.returncode == 0) == (expected == 0)
    if expected:
        expected_reason = {
            "missing-token": "CODESPACES_TEST_TOKEN is not configured",
            "list-error": "Codespaces API inaccessible",
            "missing-space": "selected Codespace is not running or accessible",
            "stopped-space": "selected Codespace is not running or accessible",
            "ssh-error": "remote probes failed",
            "ssh-noop": "missing remote success evidence",
            "ssh-failure-after-marker": "remote probes failed",
        }[mode]
        assert expected_reason in result.stderr.decode()
    else:
        assert f"CODESPACE_RUNTIME_SMOKE_OK={SHA}" in (tmp_path / "codespace-smoke.log").read_text()


@pytest.mark.parametrize(
    "mode",
    [
        "wrong-sha",
        "dirty",
        "lock-failure",
        "health-failure",
        "health-503",
        "health-malformed",
        "unknown-database",
        "unsafe-component-status",
        "frontend-http-failure",
        "frontend-failure",
        "frontend-title-failure",
        "cli-failure",
        "success",
    ],
)
def test_remote_probes_fail_closed(tmp_path: Path, mode: str) -> None:
    make_stub(
        tmp_path,
        "git",
        """
case "$1" in
  rev-parse) if [[ "$MODE" == wrong-sha ]]; then echo different; else echo "$EXPECTED_SHA"; fi ;;
  status) if [[ "$MODE" == dirty ]]; then echo " M backend/main.py"; fi ;;
esac
""",
    )
    make_stub(
        tmp_path,
        "poetry",
        """
if [[ "$1" == check && "$MODE" == lock-failure ]]; then exit 2; fi
if [[ "$1" == run && "$MODE" == cli-failure ]]; then exit 2; fi
""",
    )
    make_stub(
        tmp_path,
        "curl",
        """
case "$*" in
  *8000*)
    if [[ "$MODE" == health-failure ]]; then exit 22; fi
    if [[ "$MODE" == health-503 ]]; then echo '{"detail":"synthetic-secret-test-only"}'; echo 503; exit 0; fi
    if [[ "$MODE" == health-malformed ]]; then echo 'not json synthetic-secret-test-only'; echo 200; exit 0; fi
    if [[ "$MODE" == unsafe-component-status ]]; then echo '{"status":"healthy","components":{"datastore":{"status":"synthetic-secret-test-only"}}}'; echo 200; exit 0; fi
    if [[ "$MODE" == unknown-database ]]; then
      echo '{"status":"healthy","components":{"datastore":{"status":"unknown"}}}'; echo 200
    else
      echo '{"status":"healthy","components":{"vectordb":{"status":"healthy"},"datastore":{"status":"healthy"},"file_system":{"status":"healthy"},"watsonx":{"status":"skipped"}}}'; echo 200
    fi ;;
  *3000*)
    if [[ "$MODE" == frontend-http-failure ]]; then exit 22; fi
    if [[ "$MODE" == frontend-failure ]]; then echo 'wrong response';
    elif [[ "$MODE" == frontend-title-failure ]]; then echo '<html><title>wrong title</title><div id="root"></div></html>';
    else echo '<html><title>RAG Modulo Agentic Platform</title><div id="root"></div></html>'; fi ;;
  *) exit 99 ;;
esac
""",
    )
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ.get('PATH', '')}", MODE=mode, EXPECTED_SHA=SHA)
    # The actual remote script normally changes to /workspaces/rag_modulo.
    # Shadow only cd in this test process; all probes and assertions are unchanged.
    result = subprocess.run(
        [
            "bash",
            "-c",
            'cd() { builtin cd "$WORKSPACE_TEST"; }; source "$1" "$2"',
            "_",
            str(ROOT / "scripts/codespace-runtime-probes.sh"),
            SHA,
        ],
        env=dict(env, WORKSPACE_TEST=str(tmp_path)),
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode == 0) == (mode == "success")
    assert (f"CODESPACE_RUNTIME_SMOKE_OK={SHA}" in result.stdout) == (mode == "success")
    if mode == "success":
        assert "Component watsonx: skipped" in result.stdout
    else:
        reason = {
            "wrong-sha": "checkout differs from workflow SHA",
            "dirty": "checkout is not clean",
            "lock-failure": "Poetry lock check failed",
            "health-failure": "Backend health request failed",
            "health-503": "Backend health HTTP 503",
            "health-malformed": "Backend health response lacks valid component JSON",
            "unknown-database": "Backend required component health check failed",
            "unsafe-component-status": "Backend required component health check failed",
            "frontend-http-failure": "Frontend HTTP request failed",
            "frontend-failure": "Frontend HTML missing application root",
            "frontend-title-failure": "Frontend HTML missing application title",
            "cli-failure": "CLI help failed",
        }[mode]
        assert reason in result.stderr
        assert "synthetic-secret-test-only" not in result.stdout + result.stderr
        if mode == "unknown-database":
            assert "Component datastore: unknown" in result.stdout
        if mode == "unsafe-component-status":
            assert "Component datastore: unrecognized" in result.stdout


def test_workflow_is_manual_and_reports_required_probe_outcome() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/codespace-testing.yml").read_text())
    # PyYAML uses YAML 1.1 and decodes the Actions key `on` as boolean true.
    assert set(workflow.get("on", workflow.get(True))) == {"workflow_dispatch"}
    steps = workflow["jobs"]["codespace-testing"]["steps"]
    smoke = next(step for step in steps if step.get("id") == "smoke")
    assert "check_codespace_runtime.sh" in smoke["run"]
    assert not smoke.get("continue-on-error", False)


@pytest.mark.parametrize("status", ["failure", "skipped", "cancelled", "", "success"])
def test_summary_rejects_non_success(tmp_path: Path, status: str) -> None:
    steps = yaml.safe_load((ROOT / ".github/workflows/codespace-testing.yml").read_text())["jobs"]["codespace-testing"][
        "steps"
    ]
    report = next(step["run"] for step in steps if step.get("name") == "Report runtime outcome")
    env = dict(os.environ, SMOKE=status, GITHUB_STEP_SUMMARY=str(tmp_path / "summary"))
    result = subprocess.run(["bash", "-e", "-c", report], env=env, check=False)
    assert (result.returncode == 0) == (status == "success")


@pytest.mark.parametrize("script", ["check_codespace_runtime.sh", "codespace-runtime-probes.sh"])
def test_missing_jq_fails_with_explicit_prerequisite(tmp_path: Path, script: str) -> None:
    # Run the actual script with only an absolute Bash interpreter available.
    # A missing tool must be reported before trying any external connection.
    bash = shutil.which("bash")
    assert bash is not None
    env = dict(
        os.environ,
        PATH=str(tmp_path),
        GH_TOKEN="fixture-token",
        CODESPACE_NAME="test-space",
        GITHUB_SHA=SHA,
        GITHUB_REPOSITORY="manavgup/rag_modulo",
    )
    result = subprocess.run(
        [bash, str(ROOT / "scripts" / script), SHA], env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode != 0
    assert "jq is required" in result.stderr
    assert "CODESPACE_RUNTIME_SMOKE_OK" not in result.stdout
