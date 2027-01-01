"""Undispatched CLI methods that the spec does not describe are deleted."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SOURCE = Path(__file__).resolve().parents[3] / "backend/rag_solution/cli/commands/search.py"


def test_undispatched_methods_are_deleted() -> None:
    source = SOURCE.read_text(encoding="utf-8")
    assert "def batch_search(" not in source
    assert "def get_search_history(" not in source
    assert "def list_saved_searches(" not in source
    assert "def save_search(" not in source
