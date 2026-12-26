"""Regression tests for preflight's command selection and failure propagation."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/preflight.sh"
BACKEND_COMMANDS = [
    ["poetry", "check", "--lock"],
    ["poetry", "run", "python"],
    ["poetry", "run", "ruff", "check"],
    ["poetry", "run", "ruff", "format"],
    ["poetry", "run", "pytest"],
]
FRONTEND_COMMANDS = [["npm", "run", "test:ci"]]
GIT_COMMANDS = [["git", "diff", "--check", "HEAD"]]


@pytest.fixture
def commands(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """Place recording stubs before real executables on PATH."""
    stub = (
        f"#!{sys.executable}\n"
        "import json, os, pathlib, sys\n"
        "command = [pathlib.Path(sys.argv[0]).name, *sys.argv[1:]]\n"
        "with open(os.environ['LOG'], 'a') as log:\n"
        "    print(json.dumps([command, os.getcwd(), os.environ.get('CI'), os.environ.get('TESTING')]), file=log)\n"
        "sys.exit(17 if ' '.join(command).startswith(os.environ['FAIL_AT']) else 0)\n"
    )
    for name in ("git", "poetry", "npm"):
        path = tmp_path / name
        path.write_text(stub)
        path.chmod(0o700)
    log = tmp_path / "calls.jsonl"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "LOG": str(log),
        "FAIL_AT": "never-fail",
    }
    return log, env


def run_preflight(
    commands: tuple[Path, dict[str, str]], mode: list[str], fail_at: str = "never-fail"
) -> tuple[subprocess.CompletedProcess[str], list]:
    """Exercise the public script from outside the repository root."""
    log, env = commands
    result = subprocess.run(
        ["bash", str(SCRIPT), *mode],
        cwd=log.parent,
        env={**env, "FAIL_AT": fail_at},
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    records = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return result, records


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ([], GIT_COMMANDS + BACKEND_COMMANDS + FRONTEND_COMMANDS),
        (["--backend"], GIT_COMMANDS + BACKEND_COMMANDS),
        (["--frontend"], GIT_COMMANDS + FRONTEND_COMMANDS),
        (["--full"], GIT_COMMANDS + BACKEND_COMMANDS + FRONTEND_COMMANDS + [["npm", "run", "build"]]),
    ],
)
def test_preflight_selection(commands: tuple[Path, dict[str, str]], mode: list[str], expected: list[list[str]]) -> None:
    result, records = run_preflight(commands, mode)
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(records) == len(expected)
    for (actual, cwd, ci, testing), prefix in zip(records, expected, strict=True):
        assert actual[: len(prefix)] == prefix
        if prefix[0] == "npm":
            assert cwd == str(ROOT / "frontend")
            assert ci == "true"
        else:
            assert cwd == str(ROOT)
        if prefix[-1] == "pytest":
            assert testing == "true"
            assert "tests/unit/" in actual
            assert ("--cov=backend/rag_solution" in actual) == (mode == ["--full"])
    assert "not the GitHub CI gate" in result.stdout
    assert "GitHub" in result.stdout
    assert "Not run:" in result.stdout


@pytest.mark.parametrize(
    ("failed", "label"),
    [
        ("git diff", "Working tree whitespace/conflict markers"),
        ("poetry check", "Poetry lock consistency"),
        ("poetry run python", "Pre-commit YAML syntax"),
        ("poetry run ruff check", "Backend Ruff lint"),
        ("poetry run ruff format", "Backend Ruff format"),
        ("poetry run pytest", "Backend unit tests"),
        ("npm run test:ci", "Frontend unit tests and coverage evidence"),
        ("npm run build", "Frontend production build"),
    ],
)
def test_preflight_stops_on_failure(commands: tuple[Path, dict[str, str]], failed: str, label: str) -> None:
    result, records = run_preflight(commands, ["--full"], fail_at=failed)
    assert result.returncode == 17
    assert f"FAIL: {label} (exit 17," in result.stderr
    assert " ".join(records[-1][0]).startswith(failed)
    assert "Local preflight passed" not in result.stdout


@pytest.mark.parametrize("mode", [["--bogus"], ["--backend", "--frontend"]])
def test_preflight_invalid_arguments(commands: tuple[Path, dict[str, str]], mode: list[str]) -> None:
    result, records = run_preflight(commands, mode)
    assert result.returncode == 2
    assert "Usage:" in result.stderr
    assert not records
