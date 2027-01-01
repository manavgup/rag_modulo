"""Conversation CLI contract tests.

rag-cli does not register a conversations command. docs/specs/cli.md records that
commands/conversations.py still calls /api/chat, tracked by issue #1019.
"""

# Expected behavior comes from docs/specs/cli.md.

from __future__ import annotations

from pathlib import Path

import pytest

from rag_solution.cli.main import main_cli

pytestmark = pytest.mark.unit


def test_conversations_command_is_not_registered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    try:
        code = main_cli(["conversations", "list"]).exit_code
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    output = capsys.readouterr()
    combined = output.out + output.err
    assert code != 0
    assert "conversations" in combined or "invalid choice" in combined
