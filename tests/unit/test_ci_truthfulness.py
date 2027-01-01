"""Exercise the legacy verification gate with deliberately failing inputs."""

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/05-ci.yml"
JUNIT_CHECK = ROOT / "scripts/check_ci_junit.py"


def load_steps(job: str) -> list[dict[str, Any]]:
    """Load the executable shell snippets, not a reimplementation."""
    return yaml.safe_load(WORKFLOW.read_text())["jobs"][job]["steps"]


@pytest.mark.parametrize(
    ("xml", "expected"),
    [
        (None, 1),
        ("not xml", 1),
        ("<testsuites/>", 1),
        ("<testsuite><testcase><skipped/></testcase></testsuite>", 1),
        ("<testsuite><testcase/><testcase><failure/></testcase></testsuite>", 1),
        ("<testsuite><testcase/><testcase><error/></testcase></testsuite>", 1),
        ("<testsuite><testcase/><testcase><skipped/></testcase></testsuite>", 0),
    ],
)
def test_junit_evidence(tmp_path: Path, xml: str | None, expected: int) -> None:
    path = tmp_path / "junit.xml"
    if xml is not None:
        path.write_text(xml)
    result = subprocess.run([sys.executable, str(JUNIT_CHECK), str(path)], capture_output=True, check=False)
    assert result.returncode == expected


@pytest.mark.parametrize("required", ["FORMAT", "LINT", "ATOMIC"])
@pytest.mark.parametrize("outcome", ["failure", "skipped", "cancelled", ""])
def test_step_summary_rejects_non_success(tmp_path: Path, required: str, outcome: str) -> None:
    summary = next(step for step in load_steps("lint-and-unit") if step.get("name") == "Summarize actual step outcomes")
    env = dict(
        os.environ,
        FORMAT="success",
        LINT="success",
        ATOMIC="success",
        MYPY="failure",
        BANDIT="failure",
        SAFETY="failure",
        COVERAGE="failure",
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
    )
    env[required] = outcome
    result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", summary["run"]], env=env, check=False)
    assert result.returncode != 0
    assert "Atomic coverage 60% target: failure" in (tmp_path / "summary").read_text()


@pytest.mark.parametrize("required", ["ISOLATION", "ATOMIC_STATIC"])
@pytest.mark.parametrize("outcome", ["failure", "skipped", "cancelled", ""])
def test_job_summary_rejects_non_success(tmp_path: Path, required: str, outcome: str) -> None:
    report = load_steps("report")[0]["run"]
    env = dict(
        os.environ,
        ISOLATION="success",
        ATOMIC_STATIC="success",
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
    )
    env[required] = outcome
    assert subprocess.run(["bash", "-e", "-o", "pipefail", "-c", report], env=env, check=False).returncode != 0


def test_atomic_workflow_runs_on_every_main_pull_request() -> None:
    raw = WORKFLOW.read_text()
    workflow = yaml.safe_load(raw)
    trigger = workflow.get("on", workflow.get(True))
    pull_request = trigger["pull_request"]
    assert pull_request["branches"] == ["main"]
    assert "paths" not in pull_request
    assert "pytest tests/ -m atomic" in raw


def test_required_tests_and_checks_do_not_suppress_exit_status() -> None:
    steps = {step.get("id"): step for step in load_steps("lint-and-unit")}
    for name in ("format", "lint", "atomic"):
        assert not steps[name].get("continue-on-error", False)
    for name in ("mypy", "bandit", "safety", "coverage"):
        assert steps[name]["continue-on-error"] is True
    assert "--fail-under=60" in steps["coverage"]["run"]
    assert "poetry lock" not in WORKFLOW.read_text()
    assert "poetry check --lock" in WORKFLOW.read_text()


def test_all_required_success_does_not_claim_diagnostics_passed(tmp_path: Path) -> None:
    summary = next(step for step in load_steps("lint-and-unit") if step.get("name") == "Summarize actual step outcomes")
    env = dict(
        os.environ,
        FORMAT="success",
        LINT="success",
        ATOMIC="success",
        MYPY="failure",
        BANDIT="failure",
        SAFETY="failure",
        COVERAGE="failure",
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
    )
    assert subprocess.run(["bash", "-e", "-o", "pipefail", "-c", summary["run"]], env=env, check=False).returncode == 0
    text = (tmp_path / "summary").read_text()
    assert "Atomic coverage 60% target: failure" in text
    assert "Informational diagnostics" in text


@pytest.mark.parametrize(
    ("exit_code", "xml", "coverage", "expected", "error"),
    [
        (2, "", True, 2, ""),
        (0, "<testsuite/>", True, 1, "Invalid required test evidence"),
        (0, "<testsuite><testcase><skipped/></testcase></testsuite>", True, 1, "Invalid required test evidence"),
        (0, "<testsuite><testcase/></testsuite>", True, 0, ""),
        (0, "<testsuite><testcase/></testsuite>", False, 1, ""),
    ],
)
def test_required_atomic_command_rejects_failed_or_empty_execution(
    tmp_path: Path, exit_code: int, xml: str, coverage: bool, expected: int, error: str
) -> None:
    # Execute the exact workflow step. Supply valid coverage for the JUnit
    # negative cases so those cannot pass due to missing coverage instead.
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/check_ci_junit.py").write_text(JUNIT_CHECK.read_text())
    stub = tmp_path / "poetry"
    coverage_cmd = "printf '<coverage/>' > atomic-coverage.xml" if coverage else ":"
    stub.write_text(f"#!/bin/bash\nprintf '%s' '{xml}' > atomic-junit.xml\n{coverage_cmd}\nexit {exit_code}\n")
    stub.chmod(0o755)
    # setup-python provides `python` in Actions; reproduce that using the same
    # interpreter as pytest instead of assuming it exists on the developer PATH.
    (tmp_path / "python").symlink_to(sys.executable)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ.get('PATH', '')}")
    run = next(step["run"] for step in load_steps("lint-and-unit") if step.get("id") == "atomic")
    result = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", run], cwd=tmp_path, env=env, check=False, capture_output=True, text=True
    )
    assert result.returncode == expected
    if error:
        assert error in result.stderr


def test_job_report_passes_when_both_jobs_succeed(tmp_path: Path) -> None:
    report = load_steps("report")[0]["run"]
    env = dict(os.environ, ISOLATION="success", ATOMIC_STATIC="success", GITHUB_STEP_SUMMARY=str(tmp_path / "summary"))
    assert subprocess.run(["bash", "-e", "-o", "pipefail", "-c", report], env=env, check=False).returncode == 0


@pytest.mark.parametrize(("command", "expected"), [("true | cat", 0), ("false | cat", 1)])
def test_workflow_shell_preserves_pipeline_failure(tmp_path: Path, command: str, expected: int) -> None:
    """Derive shell flags from the workflow, not hardcoded strict test flags."""
    workflow = yaml.safe_load(WORKFLOW.read_text())
    shell = workflow.get("defaults", {}).get("run", {}).get("shell")
    # Actions uses bash --noprofile --norc -eo pipefail {0} for explicit
    # shell: bash and bash -e {0} when shell is unspecified on Linux.
    assert shell in (None, "bash")
    for job in workflow["jobs"].values():
        assert job.get("defaults", {}).get("run", {}).get("shell", shell) == shell
        assert all(step.get("shell", shell) == shell for step in job["steps"] if "run" in step)
    script = tmp_path / "workflow-step.sh"
    script.write_text(command + "\n")
    args = ["bash", "--noprofile", "--norc", "-eo", "pipefail"] if shell == "bash" else ["bash", "-e"]
    result = subprocess.run([*args, str(script)], capture_output=True, check=False)
    assert result.returncode == expected
