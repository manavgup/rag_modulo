"""Regression checks for the interactive and CI Node.js toolchain (issue #811)."""

import json
import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]


def _ci_node_version(workflow: str) -> str:
    config = yaml.safe_load((ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8"))
    pins = [
        step["with"]["node-version"]
        for job in config["jobs"].values()
        for step in job["steps"]
        if step.get("uses", "").startswith("actions/setup-node@")
    ]
    assert len(pins) == 1, f"Expected one Node setup in {workflow}"
    return str(pins[0])


def _frontend_verify_pin() -> str:
    version = _ci_node_version("08-frontend-tests.yml")
    assert re.fullmatch(r"\d+\.\d+\.\d+", version), f"Frontend Verify uses a floating Node version: {version}"
    return version


def test_codespaces_node_matches_frontend_verify() -> None:
    """The Node feature must select the exact tested Node release."""
    config = json.loads((ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8"))
    assert config["features"]["ghcr.io/devcontainers/features/node:1"]["version"] == _frontend_verify_pin()


def test_frontend_lint_node_matches_frontend_verify() -> None:
    """Both frontend workflows must use the same Node release."""
    assert _ci_node_version("07-frontend-lint.yml") == _frontend_verify_pin()


def test_local_node_matches_frontend_verify() -> None:
    """Local asdf tooling must match the tested Node release."""
    versions = dict(line.split() for line in (ROOT / ".tool-versions").read_text(encoding="utf-8").splitlines())
    assert versions["nodejs"] == _frontend_verify_pin()
