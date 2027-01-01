"""Chunking must not call the WatsonX tokenizer."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
CHUNKING = ROOT / "backend" / "rag_solution" / "data_ingestion" / "chunking.py"


def test_chunking_does_not_import_watsonx_tokenizer() -> None:
    text = CHUNKING.read_text(encoding="utf-8")
    assert "vectordbs.utils.watsonx" not in text
    assert "get_tokenization" in text
