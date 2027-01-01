"""Undispatched CLI methods that the spec does not describe are deleted."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SOURCE = Path(__file__).resolve().parents[3] / "backend/rag_solution/cli/commands/documents.py"


def test_undispatched_methods_are_deleted() -> None:
    source = SOURCE.read_text(encoding="utf-8")
    assert "def batch_upload_documents(" not in source
    assert "def download_document(" not in source
    assert "def get_document_chunks(" not in source
    assert "def get_processing_status(" not in source
    assert "def process_document(" not in source
    assert "def update_document(" not in source
