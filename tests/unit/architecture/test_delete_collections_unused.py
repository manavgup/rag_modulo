"""Undispatched CLI methods that the spec does not describe are deleted."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SOURCE = Path(__file__).resolve().parents[3] / "backend/rag_solution/cli/commands/collections.py"


def test_undispatched_methods_are_deleted() -> None:
    source = SOURCE.read_text(encoding="utf-8")
    assert "def create_collection_with_documents(" not in source
    assert "def get_collection_status(" not in source
    assert "def list_collection_shares(" not in source
    assert "def remove_collection_share(" not in source
    assert "def update_collection_share(" not in source
