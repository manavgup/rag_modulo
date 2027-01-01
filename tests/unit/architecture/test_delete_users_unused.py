"""Undispatched CLI methods that the spec does not describe are deleted."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SOURCE = Path(__file__).resolve().parents[3] / "backend/rag_solution/cli/commands/users.py"


def test_undispatched_methods_are_deleted() -> None:
    source = SOURCE.read_text(encoding="utf-8")
    assert "def batch_delete_users(" not in source
    assert "def batch_update_users(" not in source
    assert "def export_users(" not in source
    assert "def get_current_user(" not in source
    assert "def import_users(" not in source
