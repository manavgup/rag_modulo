"""Dead-code removal: unregistered CLI conversations module is gone."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
MODULE = ROOT / "backend" / "rag_solution" / "cli" / "commands" / "conversations.py"
CLI_MAIN = ROOT / "backend" / "rag_solution" / "cli" / "main.py"
CLI_COMMANDS_INIT = ROOT / "backend" / "rag_solution" / "cli" / "commands" / "__init__.py"


def test_cli_conversations_module_removed() -> None:
    assert not MODULE.exists()


def test_rag_cli_does_not_register_conversations() -> None:
    main_text = CLI_MAIN.read_text(encoding="utf-8")
    init_text = CLI_COMMANDS_INIT.read_text(encoding="utf-8")
    assert "ConversationCommands" not in main_text
    assert "conversations" not in init_text
    assert "/api/chat" not in main_text
