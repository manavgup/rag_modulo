"""The conversations CLI module is unused and the spec does not register the command."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit


def test_conversations_command_module_is_deleted() -> None:
    path = Path(__file__).resolve().parents[3] / "backend/rag_solution/cli/commands/conversations.py"
    assert not path.exists()
