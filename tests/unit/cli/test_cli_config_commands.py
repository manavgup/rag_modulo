"""Config CLI contract tests."""

# Expected behavior comes from docs/specs/cli.md.

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from rag_solution.cli.config import ProfileManager, RAGConfig

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[3]


def run_cli(args: list[str], home: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["PYTHONPATH"] = str(REPO / "backend")
    return subprocess.run(
        [sys.executable, "-m", "rag_solution.cli.main", *args],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )


def test_config_show_prints_default_profile(tmp_path: Path) -> None:
    result = run_cli(["--output", "json", "config", "show"], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout) == {"current_profile": "default"}


def test_config_show_reads_current_profile_file(tmp_path: Path) -> None:
    config_dir = tmp_path / ".rag-cli"
    config_dir.mkdir()
    (config_dir / "current.txt").write_text("research\n", encoding="utf-8")
    result = run_cli(["--output", "json", "config", "show"], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout) == {"current_profile": "research"}


def test_config_missing_subcommand_fails(tmp_path: Path) -> None:
    result = run_cli(["config"], tmp_path)
    assert result.returncode != 0


def test_config_unknown_subcommand_exits_2(tmp_path: Path) -> None:
    result = run_cli(["config", "nope"], tmp_path)
    assert result.returncode == 2


def test_profile_manager_creates_and_lists_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    manager = ProfileManager()
    created = manager.create_profile("lab", "http://localhost:8000")
    assert created.profile == "lab"
    assert "lab" in manager.list_profiles()
    loaded = RAGConfig.load_from_file("lab")
    assert loaded.profile == "lab"


def test_profile_manager_rejects_duplicate_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    manager = ProfileManager()
    manager.create_profile("lab", "http://localhost:8000")
    with pytest.raises(Exception):
        manager.create_profile("lab", "http://localhost:8000")


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1076 config validate crashes or reports not implemented instead of validating")
def test_config_validate_accepts_valid_settings(tmp_path: Path) -> None:
    result = run_cli(["--api-url", "http://localhost:8000", "config", "validate"], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1082 config reset is advertised by --help but returns not implemented")
def test_config_reset_restores_defaults(tmp_path: Path) -> None:
    result = run_cli(["config", "reset", "--force"], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
