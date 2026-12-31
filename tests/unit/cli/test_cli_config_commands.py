"""CLI config commands exercised through the real rag-cli entry point."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from rag_solution.cli.config import ProfileManager, RAGConfig
from rag_solution.cli.main import main_cli

pytestmark = pytest.mark.unit


def test_config_show_prints_default_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    result = main_cli(["--output", "json", "config", "show"])
    captured = capsys.readouterr()
    assert result.exit_code == 0
    assert json.loads(captured.out) == {"current_profile": "default"}


def test_config_show_reads_current_profile_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    config_dir = tmp_path / ".rag-cli"
    config_dir.mkdir()
    (config_dir / "current.txt").write_text("research\n", encoding="utf-8")
    result = main_cli(["--output", "json", "config", "show"])
    captured = capsys.readouterr()
    assert result.exit_code == 0
    assert json.loads(captured.out) == {"current_profile": "research"}


def test_config_reset_is_unimplemented(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    result = main_cli(["config", "reset", "--force"])
    assert result.exit_code == 1
    assert result.error is not None
    assert "not yet implemented" in result.error


def test_profile_manager_creates_and_lists_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    manager = ProfileManager()
    created = manager.create_profile("lab", "http://localhost:8000")
    assert created.profile == "lab"
    assert "lab" in manager.list_profiles()
    loaded = RAGConfig.load_from_file("lab")
    assert loaded.profile == "lab"
