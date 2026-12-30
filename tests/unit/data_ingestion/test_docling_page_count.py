"""Docling page count for ingestion timing (#928)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from rag_solution.data_ingestion.docling_processor import DoclingProcessor

pytestmark = pytest.mark.unit


def test_docling_page_count_from_pages_mapping():
    doc = MagicMock()
    doc.pages = {1: object(), 2: object(), 3: object()}
    assert DoclingProcessor.docling_page_count(doc) == 3


def test_docling_page_count_from_num_pages_callable():
    doc = MagicMock()
    doc.pages = None
    doc.num_pages = MagicMock(return_value=7)
    assert DoclingProcessor.docling_page_count(doc) == 7