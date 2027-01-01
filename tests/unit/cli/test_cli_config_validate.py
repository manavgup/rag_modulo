"""Config validate dispatch from docs/specs/cli.md."""

from __future__ import annotations

from pathlib import Path

import pytest

from rag_solution.cli.main import main_cli

pytestmark = pytest.mark.unit


def test_config_validate_accepts_valid_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    result = main_cli(["--api-url", "http://localhost:8000", "config", "validate"])
    output = capsys.readouterr()
    assert result.exit_code == 0, output.out + output.err
    assert "http://localhost:8000" in output.out
    assert "default" in output.out
