"""Prevent implicitly installing a second Python feature on the Python base image."""

import json
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]


def test_python_base_supplies_the_interpreter_and_feature() -> None:
    """Use the reviewed pinned Python 3.12 image, without adding the feature again."""
    config = json.loads((ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8"))
    assert re.fullmatch(
        r"mcr\.microsoft\.com/devcontainers/python:3\.12-bookworm@sha256:[a-f0-9]{64}",
        config["image"],
    ), "A change of Python base family requires a new interpreter/pipx review"
    redundant = [name for name in config["features"] if name.split(":")[0] == "ghcr.io/devcontainers/features/python"]
    assert not redundant, f"The pinned Python image already includes the Python feature: {redundant}"


def test_editor_selects_the_automatically_installed_project_environment() -> None:
    """The default editor interpreter must resolve to the root postCreate environment."""
    config = json.loads((ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8"))
    settings = config["customizations"]["vscode"]["settings"]
    assert settings["python.defaultInterpreterPath"] == "${workspaceFolder}/.venv/bin/python"
