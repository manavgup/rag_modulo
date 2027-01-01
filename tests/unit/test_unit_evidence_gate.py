"""Regression tests for the full-unit ratchet."""

import ast
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
CHECKER = ROOT / "scripts/check_unit_evidence.py"
WORKFLOW = ROOT / ".github/workflows/04-pytest.yml"


def _minimum_passes() -> int:
    """Keep gate fixtures aligned with scripts/check_unit_evidence.py."""
    tree = ast.parse(CHECKER.read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "MINIMUM_PASSES":
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, int):
                        return node.value.value
    raise AssertionError("MINIMUM_PASSES not found in check_unit_evidence.py")


FLOOR = _minimum_passes()


@pytest.mark.parametrize(
    ("passes", "skip", "expected"),
    [
        (FLOOR, None, 0),
        (FLOOR - 1, None, 1),
        (0, None, 1),
        (
            FLOOR,
            (
                "tests.unit.services.test_conversation_service_deprecation",
                "test_old_conversation_service_emits_deprecation_warning",
            ),
            0,
        ),
        (FLOOR, ("tests.unit.services.test_conversation_service_deprecation", "test_new_unexpected_skip"), 1),
        (FLOOR, ("tests.unit.other", "test_skipped"), 1),
    ],
)
def test_execution_baseline(tmp_path: Path, passes: int, skip: tuple[str, str] | None, expected: int) -> None:
    suite = ElementTree.Element("testsuite")
    for i in range(passes):
        ElementTree.SubElement(suite, "testcase", name=f"test_{i}")
    if skip:
        case = ElementTree.SubElement(suite, "testcase", classname=skip[0], name=skip[1])
        ElementTree.SubElement(case, "skipped", message="fixture")
    result_xml = tmp_path / "junit.xml"
    ElementTree.ElementTree(suite).write(result_xml)
    result = subprocess.run([sys.executable, str(CHECKER), str(result_xml)], capture_output=True, check=False)
    assert result.returncode == expected


def test_missing_report_rejected(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(CHECKER), str(tmp_path / "not-found.xml")], capture_output=True, check=False
    )
    assert result.returncode != 0


def test_unit_workflow_collects_full_tests_tree() -> None:
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["unit-tests"]["steps"]
    collect = next(step for step in steps if "pytest tests/ --collect-only" in step.get("run", ""))
    assert not collect.get("continue-on-error", False)


def test_workflow_gate_scope_and_precision() -> None:
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["unit-tests"]["steps"]
    command = next(step for step in steps if "pytest tests/unit/" in step.get("run", ""))
    assert "--cov-fail-under=51.5" in command["run"]
    assert "--cov-precision=2" in command["run"]
    assert "--cov=backend/rag_solution" in command["run"]
    assert "-rs" in command["run"]
    assert "check_unit_evidence.py unit-junit.xml" in command["run"]
    assert not command.get("continue-on-error", False)


@pytest.mark.parametrize("kind", ["failure", "error", "malformed"])
def test_failed_or_malformed_report_rejected(tmp_path: Path, kind: str) -> None:
    path = tmp_path / "unit-junit.xml"
    if kind == "malformed":
        path.write_text("<testsuite")
    else:
        suite = ElementTree.Element("testsuite")
        for i in range(FLOOR):
            ElementTree.SubElement(suite, "testcase", name=f"test_{i}")
        failing = ElementTree.SubElement(suite, "testcase", name="test_failure")
        ElementTree.SubElement(failing, kind)
        ElementTree.ElementTree(suite).write(path)
    result = subprocess.run([sys.executable, str(CHECKER), str(path)], capture_output=True, text=True, check=False)
    assert result.returncode != 0
    assert "Invalid full-unit test evidence" in result.stderr
    if kind != "malformed":
        assert "JUnit contains failed tests or errors" in result.stderr


def _write_suite(path: Path, passes: int, classname: str, name: str, message: str, skip_type: str | None) -> None:
    suite = ElementTree.Element("testsuite")
    for i in range(passes):
        ElementTree.SubElement(suite, "testcase", name=f"test_{i}")
    case = ElementTree.SubElement(suite, "testcase", classname=classname, name=name)
    skipped = ElementTree.SubElement(case, "skipped", message=message)
    if skip_type:
        skipped.set("type", skip_type)
    ElementTree.ElementTree(suite).write(path)


def _run_gate(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(CHECKER), str(path)], capture_output=True, text=True, check=False)


def _allowlisted_xfail() -> tuple[str, str, str]:
    folder = ROOT / "scripts" / "unit_known_xfails"
    for path in sorted(folder.glob("*.txt")):
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            test_id, issue = line.split()
            classname, name = test_id.split("::")
            return classname, name, issue
    raise AssertionError("no allowlisted strict xfail")


def test_allowlisted_strict_xfail_passes(tmp_path: Path) -> None:
    classname, name, issue = _allowlisted_xfail()
    path = tmp_path / "unit-junit.xml"
    _write_suite(path, FLOOR, classname, name, f"bug: {issue}", "pytest.xfail")
    result = _run_gate(path)
    assert result.returncode == 0, result.stderr


def test_unlisted_xfail_with_bug_reason_fails(tmp_path: Path) -> None:
    path = tmp_path / "unit-junit.xml"
    _write_suite(path, FLOOR, "tests.unit.other", "test_unlisted_bug", "bug: #9999", "pytest.xfail")
    result = _run_gate(path)
    assert result.returncode != 0
    assert "Unexpected skipped tests" in result.stderr


def test_plain_skip_fails(tmp_path: Path) -> None:
    path = tmp_path / "unit-junit.xml"
    _write_suite(path, FLOOR, "tests.unit.other", "test_plain_skip", "not ready", None)
    result = _run_gate(path)
    assert result.returncode != 0
    assert "Unexpected skipped tests" in result.stderr


def test_baseline_skip_passes(tmp_path: Path) -> None:
    path = tmp_path / "unit-junit.xml"
    _write_suite(
        path,
        FLOOR,
        "tests.unit.services.test_conversation_service_deprecation",
        "test_old_conversation_service_emits_deprecation_warning",
        "baseline",
        None,
    )
    result = _run_gate(path)
    assert result.returncode == 0, result.stderr


def test_missing_argument_rejected() -> None:
    result = subprocess.run([sys.executable, str(CHECKER)], capture_output=True, text=True, check=False)
    assert result.returncode != 0
    assert "Invalid full-unit test evidence" in result.stderr
