"""Config CLI contract tests."""

# Expected behavior comes from docs/specs/cli.md.

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rag_solution.cli.admin_cli import main_admin_cli
from rag_solution.cli.main import main_cli

pytestmark = pytest.mark.unit


def run_cli(
    args: list[str], home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    monkeypatch.setenv("HOME", str(home))
    try:
        code = main_cli(args).exit_code
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def run_admin(
    args: list[str], home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    monkeypatch.setenv("HOME", str(home))
    try:
        code = main_admin_cli(args)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def test_config_show_prints_default_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["--output", "json", "config", "show"], tmp_path, monkeypatch, capsys)
    assert code == 0, output
    assert json.loads(output) == {"current_profile": "default"}


def test_config_show_reads_current_profile_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config_dir = tmp_path / ".rag-cli"
    config_dir.mkdir()
    (config_dir / "current.txt").write_text("research\n", encoding="utf-8")
    code, output = run_cli(["--output", "json", "config", "show"], tmp_path, monkeypatch, capsys)
    assert code == 0, output
    assert json.loads(output) == {"current_profile": "research"}


def test_config_show_table_output_includes_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["config", "show"], tmp_path, monkeypatch, capsys)
    assert code == 0, output
    assert "default" in output


def test_admin_config_show_prints_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_admin(["--output", "json", "config", "show"], tmp_path, monkeypatch, capsys)
    assert code == 0, output
    assert json.loads(output)["current_profile"] == "default"


def test_config_unknown_subcommand_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["config", "nope"], tmp_path, monkeypatch, capsys)
    assert code == 2
    assert "invalid choice" in output or "nope" in output


def test_config_missing_subcommand_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _output = run_cli(["config"], tmp_path, monkeypatch, capsys)
    assert code != 0


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1076 config validate crashes or reports not implemented instead of validating",
)
def test_config_validate_accepts_valid_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["--api-url", "http://localhost:8000", "config", "validate"], tmp_path, monkeypatch, capsys)
    assert code == 0, output


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1082 config reset is advertised by --help but returns not implemented",
)
def test_config_reset_restores_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["config", "reset", "--force"], tmp_path, monkeypatch, capsys)
    assert code == 0, output
