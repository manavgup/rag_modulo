"""Acceptance tests for per-stage ingestion timing (#928)."""

from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from rag_solution.data_ingestion.ingestion import DocumentStore
from rag_solution.data_ingestion.ingestion_timing import (
    LOG_PREFIX,
    STAGE_DOCLING_CONVERT,
    STAGE_EMBEDDING,
    FileIngestionTiming,
    allocate_proportional,
    finalize_totals,
)
from vectordbs.data_types import Document, DocumentChunk, DocumentMetadata

pytestmark = pytest.mark.unit

REQUIRED_TIMING_KEYS = {
    "docling_convert_seconds",
    "chunking_seconds",
    "embedding_seconds",
    "vector_store_insert_seconds",
    "total_seconds",
    "chunk_count",
    "embedding_request_count",
    "embedding_batch_size",
}


def _document(document_id: str, *, chunks: int = 2, pages: int = 3) -> Document:
    return Document(
        name=f"{document_id}.pdf",
        document_id=document_id,
        path=f"/tmp/{document_id}.pdf",
        chunks=[DocumentChunk(document_id=document_id, chunk_id=f"c{i}", text=f"text {i}") for i in range(chunks)],
        metadata=DocumentMetadata(document_name=f"{document_id}.pdf", total_pages=pages, producer="IBM Docling"),
        ingestion_timing={
            "_parse_stages": {"docling_convert_seconds": 1.5, "chunking_seconds": 0.25},
            "_parse_wall_seconds": 1.75,
        },
    )


@pytest.mark.parametrize(
    ("weights", "total", "expected"),
    [
        ([2, 2], 10.0, [5.0, 5.0]),
        ([1, 3], 8.0, [2.0, 6.0]),
        ([0, 0], 4.0, [0.0, 0.0]),
    ],
)
def test_allocate_proportional(weights, total, expected):
    assert allocate_proportional(total, weights) == pytest.approx(expected)


def test_finalize_totals_sums_stages():
    report = FileIngestionTiming(
        file_path="/tmp/a.pdf",
        document_id="a",
        filename="a.pdf",
        docling_convert_seconds=1.0,
        chunking_seconds=0.5,
        embedding_seconds=2.0,
        vector_store_insert_seconds=0.5,
    )
    finalize_totals([report])
    assert report.total_seconds == pytest.approx(4.0)


@pytest.mark.asyncio
async def test_ingest_documents_sequential_records_all_stages(caplog):
    settings = SimpleNamespace(ingestion_file_concurrency=1, embedding_batch_size=8)
    store = DocumentStore(MagicMock(), "col", settings)
    docs = [_document("doc-1")]

    async def _fake_process(_paths, _ids, _batch):
        return docs

    with (
        patch.object(store, "_process_files", side_effect=_fake_process),
        patch.object(store, "_embed_documents_batch", return_value=docs),
        patch("rag_solution.data_ingestion.ingestion.plan_embedding_request_stats", return_value=(2, 8)),
        patch.object(store, "store_documents_in_vector_store"),
    ):
        caplog.set_level("INFO")
        result = await store.ingest_documents(["/tmp/doc-1.pdf"], ["doc-1"])

    assert len(result) == 1
    timing = result[0].ingestion_timing
    assert timing is not None
    assert REQUIRED_TIMING_KEYS.issubset(timing.keys())
    assert timing["chunk_count"] == 2
    assert timing["page_count"] == 3
    assert timing["embedding_request_count"] == 2
    assert timing["embedding_batch_size"] == 8
    assert any(LOG_PREFIX in record.message for record in caplog.records)


@pytest.mark.asyncio
async def test_ingest_documents_concurrent_path_attaches_timing():
    settings = SimpleNamespace(ingestion_file_concurrency=2, embedding_batch_size=16)
    store = DocumentStore(MagicMock(), "col", settings)

    async def _fake_process(_paths, _ids, _batch):
        return [_document("id-first", chunks=1), _document("id-second", chunks=3)]

    with (
        patch.object(store, "_process_files", side_effect=_fake_process),
        patch.object(store, "_embed_documents_batch", side_effect=lambda d: d),
        patch("rag_solution.data_ingestion.ingestion.plan_embedding_request_stats", return_value=(1, 16)),
        patch.object(store, "store_documents_in_vector_store"),
    ):
        await store.ingest_documents(["/tmp/first.pdf", "/tmp/second.pdf"], ["id-first", "id-second"])

    assert len(store.last_ingestion_timings) == 2
    assert store.last_ingestion_timings[1]["chunk_count"] == 3


@pytest.mark.asyncio
async def test_ingest_documents_parse_failure_records_failed_stage():
    settings = SimpleNamespace(ingestion_file_concurrency=1, embedding_batch_size=8)
    store = DocumentStore(MagicMock(), "col", settings)

    async def _boom(_paths, _ids, batch):
        batch.mark_failed("doc-1", STAGE_DOCLING_CONVERT, "parse failed")
        raise RuntimeError("parse failed")

    with patch.object(store, "_process_files", side_effect=_boom), pytest.raises(RuntimeError):
        await store.ingest_documents(["/tmp/a.pdf"], ["doc-1"])

    assert store.last_ingestion_timings[0]["failed_stage"] == STAGE_DOCLING_CONVERT


@pytest.mark.asyncio
async def test_ingest_documents_embedding_failure_records_failed_stage():
    settings = SimpleNamespace(ingestion_file_concurrency=1, embedding_batch_size=8)
    store = DocumentStore(MagicMock(), "col", settings)
    docs = [_document("doc-1")]

    async def _fake_process(_paths, _ids, _batch):
        return docs

    def _embed_fail(_docs):
        time.sleep(0.01)
        raise ValueError("embedding failed")

    with (
        patch.object(store, "_process_files", side_effect=_fake_process),
        patch.object(store, "_embed_documents_batch", side_effect=_embed_fail),
        patch("rag_solution.data_ingestion.ingestion.plan_embedding_request_stats", return_value=(1, 8)),
        pytest.raises(ValueError, match="embedding failed"),
    ):
        await store.ingest_documents(["/tmp/doc-1.pdf"], ["doc-1"])

    failed = store.last_ingestion_timings[0]
    assert failed["failed_stage"] == STAGE_EMBEDDING
    assert failed["docling_convert_seconds"] > 0
    assert failed["embedding_seconds"] == 0