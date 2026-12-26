"""Regression tests for the shared Poetry release (issue #811)."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILES = (
    "backend/Dockerfile.backend",
    "backend/Dockerfile.dev",
    "backend/Dockerfile.test",
    "Dockerfile.codeengine",
)
POETRY_ACTION_WORKFLOWS = (
    "04-pytest.yml",
    "05-ci.yml",
    "makefile-testing.yml",
    "poetry-lock-check.yml",
)


def _poetry_version() -> str:
    hook = (ROOT / ".devcontainer" / "post-create.sh").read_text(encoding="utf-8")
    match = re.search(r"^poetry_version=(\d+\.\d+\.\d+)$", hook, re.MULTILINE)
    assert match is not None, "Codespaces must use an exact Poetry release"
    return match.group(1)


def test_local_poetry_version_matches_codespaces() -> None:
    """The asdf pin and Make bootstrap mirror the tested Codespaces release."""
    version = _poetry_version()
    versions = dict(line.split() for line in (ROOT / ".tool-versions").read_text(encoding="utf-8").splitlines())
    assert versions["poetry"] == version
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert f"POETRY_VERSION := {version}" in makefile
    assert '$(PYTHON) - --version "$(POETRY_VERSION)"' in makefile


@pytest.mark.parametrize("path", DOCKERFILES)
def test_docker_poetry_version_matches_codespaces(path: str) -> None:
    """Every Poetry-installing Dockerfile pins the same release."""
    source = (ROOT / path).read_text(encoding="utf-8")
    assert f"POETRY_VERSION={_poetry_version()} " in source


@pytest.mark.parametrize("name", POETRY_ACTION_WORKFLOWS)
def test_poetry_action_version_matches_codespaces(name: str) -> None:
    """Every Poetry setup action uses the exact tested release, not latest."""
    source = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
    config = yaml.safe_load(source)
    pins = [
        step["with"]["version"]
        for job in config["jobs"].values()
        for step in job["steps"]
        if step.get("uses", "").startswith("snok/install-poetry@")
    ]
    assert pins == [_poetry_version()]


@pytest.mark.parametrize(("name", "expected_count"), [("01-lint.yml", 4), ("05-ci.yml", 1)])
def test_pip_poetry_install_is_pinned(name: str, expected_count: int) -> None:
    """Every direct CI pip installation explicitly requests the tested release."""
    source = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
    commands = re.findall(r'^\s*pip install ("?poetry[^\r\n]*)$', source, re.MULTILINE)
    assert commands == [f'"poetry=={_poetry_version()}"'] * expected_count


@pytest.mark.parametrize(("version", "expected"), [("2.1.3", 2), (_poetry_version(), 0)])
def test_make_venv_checks_existing_poetry_version(tmp_path: Path, version: str, expected: int) -> None:
    """Existing project environments still reject an incompatible Poetry CLI."""
    shutil.copy(ROOT / "Makefile", tmp_path / "Makefile")
    activate = tmp_path / ".venv" / "bin" / "activate"
    activate.parent.mkdir(parents=True)
    activate.touch()
    stub = tmp_path / "poetry"
    stub.write_text(f"#!/bin/sh\nprintf 'Poetry (version {version})\\n'\n", encoding="utf-8")
    stub.chmod(0o755)

    result = subprocess.run(
        ["make", "venv", f"POETRY={stub}"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == expected, result.stdout + result.stderr
    if expected:
        assert f"Expected Poetry {_poetry_version()}" in result.stderr
