"""Year preference for multi-year collections (issue 871)."""

import pytest

from rag_solution.search.year_preference import prefer_query_year
from vectordbs.data_types import DocumentChunk, DocumentChunkMetadata, QueryResult, Source

pytestmark = pytest.mark.unit


def _result(document_id: str, text: str) -> QueryResult:
    chunk = DocumentChunk(
        chunk_id=f"{document_id}-chunk",
        text=text,
        document_id=document_id,
        metadata=DocumentChunkMetadata(source=Source.PDF, document_id=document_id),
    )
    return QueryResult(chunk=chunk, score=0.5)


FILENAMES = {
    "ibm-2024": "ibm-2024-full.pdf",
    "ibm-2025": "ibm-2025-full.pdf",
    "rbc-2024": "rbc-2024-full.pdf",
    "rbc-2025": "rbc-2025-full.pdf",
    "notes": "notes.pdf",
}


def test_single_year_drops_other_year_reports() -> None:
    results = [
        _result("ibm-2024", "Total revenue 2024"),
        _result("ibm-2025", "Total revenue 2025"),
        _result("rbc-2024", "Net income 2024"),
        _result("rbc-2025", "Net income 2025"),
        _result("notes", "General notes"),
    ]
    kept = prefer_query_year(
        "What was IBM's total revenue for 2024 in millions of dollars?",
        results,
        FILENAMES,
    )
    kept_ids = [r.chunk.document_id for r in kept if r.chunk]
    assert kept_ids == ["ibm-2024", "rbc-2024", "notes"]


def test_no_year_keeps_current_results() -> None:
    results = [_result("ibm-2024", "a"), _result("ibm-2025", "b")]
    kept = prefer_query_year("What was IBM's total revenue?", results, FILENAMES)
    assert kept == results


def test_two_years_keeps_current_results() -> None:
    results = [_result("ibm-2024", "a"), _result("ibm-2025", "b")]
    kept = prefer_query_year("Compare IBM revenue in 2024 and 2025", results, FILENAMES)
    assert kept == results


def test_filter_that_removes_everything_keeps_original() -> None:
    results = [_result("ibm-2025", "only 2025")]
    kept = prefer_query_year("IBM revenue for 2024", results, FILENAMES)
    assert kept == results
