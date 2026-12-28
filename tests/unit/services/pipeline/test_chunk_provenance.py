"""Unit tests for search pipeline chunk provenance helpers."""

from __future__ import annotations

from uuid import uuid4

import pytest

from rag_solution.schemas.search_schema import SearchInput
from rag_solution.services.pipeline.chunk_provenance import (
    chunk_descriptor,
    chunk_descriptors_from_results,
    exclude_chunks_by_id,
    merge_chunk_provenance,
)
from rag_solution.services.pipeline.search_context import SearchContext
from vectordbs.data_types import DocumentChunk, DocumentChunkMetadata, QueryResult, Source


def _result(chunk_id: str, text: str = "chunk text", page: int = 1) -> QueryResult:
    doc_id = str(uuid4())
    chunk = DocumentChunk(
        chunk_id=chunk_id,
        document_id=doc_id,
        text=text,
        metadata=DocumentChunkMetadata(source=Source.PDF, page_number=page, chunk_number=0, document_id=doc_id),
    )
    return QueryResult(chunk=chunk, score=0.5)


@pytest.mark.unit
def test_chunk_descriptor_includes_excerpt() -> None:
    desc = chunk_descriptor(_result("abc", text="Net income 16,240"))
    assert desc is not None
    assert desc["chunk_id"] == "abc"
    assert desc["page_number"] == 1
    assert "16,240" in desc["excerpt"]


@pytest.mark.unit
def test_exclude_chunks_by_id() -> None:
    results = [_result("keep"), _result("drop")]
    filtered = exclude_chunks_by_id(results, {"drop"})
    assert len(filtered) == 1
    assert filtered[0].chunk.chunk_id == "keep"


@pytest.mark.unit
def test_merge_chunk_provenance_accumulates() -> None:
    user_id = uuid4()
    collection_id = uuid4()
    search_input = SearchInput(user_id=user_id, collection_id=collection_id, question="q")
    context = SearchContext(search_input=search_input, user_id=user_id, collection_id=collection_id)
    merge_chunk_provenance(context, retrieved=chunk_descriptors_from_results([_result("a")]))
    merge_chunk_provenance(context, prompt=chunk_descriptors_from_results([_result("a")]))
    provenance = context.metadata["chunk_provenance"]
    assert provenance["retrieved"][0]["chunk_id"] == "a"
    assert provenance["prompt"][0]["chunk_id"] == "a"
