"""Acceptance tests for per-stage ingestion timing (#928)."""

from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from core.custom_exceptions import DocumentStorageError
from rag_solution.data_ingestion.ingestion import DocumentStore
from rag_solution.data_ingestion.ingestion_timing import (
    LOG_PREFIX,
    STAGE_DOCLING_CONVERT,
    STAGE_EMBEDDING,
    STAGE_VECTOR_STORE,
    FileIngestionTiming,
    IngestionTimingBatch,
    allocate_proportional,
    allocate_proportional_int,
    finalize_totals,
    page_count_for_document,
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

    async def _fake_process(paths, ids, batch):
        for file_path, document_id in zip(paths, ids or ["doc-1"], strict=True):
            file_docs = [doc for doc in docs if doc.document_id == document_id]
            store._record_parse_results(batch, file_path, document_id, file_docs, 1.75)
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
    assert timing["embedding_request_count_batch_total"] == 2
    assert timing["embedding_batch_size"] == 8
    assert any(LOG_PREFIX in record.message for record in caplog.records)


@pytest.mark.asyncio
async def test_concurrent_process_files_records_per_file_parse_timing():
    """Concurrent INGESTION_FILE_CONCURRENCY path records timing via _collect_documents_sync."""
    settings = SimpleNamespace(ingestion_file_concurrency=2, embedding_batch_size=16)
    store = DocumentStore(MagicMock(), "col", settings)
    batch = IngestionTimingBatch()
    batch.register_file("/tmp/first.pdf", "id-first")
    batch.register_file("/tmp/second.pdf", "id-second")

    def fake_collect(_settings, file_path, document_id):
        chunks = 1 if document_id == "id-first" else 3
        doc = _document(document_id, chunks=chunks, pages=4)
        doc.ingestion_timing = {
            **(doc.ingestion_timing or {}),
            "_parse_wall_seconds": 2.0 if document_id == "id-first" else 4.0,
        }
        return [doc]

    with patch("rag_solution.data_ingestion.ingestion._collect_documents_sync", side_effect=fake_collect):
        await store._process_files(
            ["/tmp/first.pdf", "/tmp/second.pdf"],
            ["id-first", "id-second"],
            batch,
        )

    first = batch.reports["id-first"]
    second = batch.reports["id-second"]
    assert first.docling_convert_seconds == pytest.approx(1.5)
    assert first.chunking_seconds == pytest.approx(0.25)
    assert second.chunk_count == 3
    assert second.page_count == 4


@pytest.mark.asyncio
async def test_ingest_documents_concurrent_path_attaches_timing():
    settings = SimpleNamespace(ingestion_file_concurrency=2, embedding_batch_size=16)
    store = DocumentStore(MagicMock(), "col", settings)

    def fake_collect(_settings, _file_path, document_id):
        chunks = 1 if document_id == "id-first" else 3
        return [_document(document_id, chunks=chunks)]

    with (
        patch("rag_solution.data_ingestion.ingestion._collect_documents_sync", side_effect=fake_collect),
        patch.object(store, "_embed_documents_batch", side_effect=lambda d: d),
        patch("rag_solution.data_ingestion.ingestion.plan_embedding_request_stats", return_value=(1, 16)),
        patch.object(store, "store_documents_in_vector_store"),
    ):
        await store.ingest_documents(["/tmp/first.pdf", "/tmp/second.pdf"], ["id-first", "id-second"])

    assert len(store.last_ingestion_timings) == 2
    assert store.last_ingestion_timings[0]["chunk_count"] == 1
    assert store.last_ingestion_timings[1]["chunk_count"] == 3
    assert store.last_ingestion_timings[1]["total_seconds"] > 0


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

    async def _fake_process(paths, ids, batch):
        for file_path, document_id in zip(paths, ids or ["doc-1"], strict=True):
            store._record_parse_results(batch, file_path, document_id, docs, 1.75)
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


def test_allocate_proportional_int_splits_batch_requests():
    assert allocate_proportional_int(5, [1, 4]) == [1, 4]
    assert sum(allocate_proportional_int(7, [2, 2, 3])) == 7


def test_page_count_uses_parse_page_count_when_metadata_empty():
    document = _document("doc-1", pages=0)
    document.metadata.total_pages = None
    document.ingestion_timing = {
        "_parse_stages": {"docling_convert_seconds": 1.0, "chunking_seconds": 0.1},
        "_parse_page_count": 12,
    }
    assert page_count_for_document([document], "doc-1") == 12


@pytest.mark.asyncio
async def test_ingest_without_document_ids_matches_timing_document_id():
    settings = SimpleNamespace(ingestion_file_concurrency=1, embedding_batch_size=8)
    store = DocumentStore(MagicMock(), "col", settings)
    generated = ["generated-doc-id"]

    def _fake_id():
        return generated[0]

    docs_holder: list[Document] = []

    async def _fake_process(paths, ids, batch):
        assert ids == generated
        doc = _document(ids[0])
        docs_holder.append(doc)
        store._record_parse_results(batch, paths[0], ids[0], [doc], 1.0)
        return [doc]

    with (
        patch("rag_solution.data_ingestion.ingestion.IdentityService.generate_document_id", side_effect=_fake_id),
        patch.object(store, "_process_files", side_effect=_fake_process),
        patch.object(store, "_embed_documents_batch", side_effect=lambda d: d),
        patch("rag_solution.data_ingestion.ingestion.plan_embedding_request_stats", return_value=(1, 8)),
        patch.object(store, "store_documents_in_vector_store"),
    ):
        await store.ingest_documents(["/tmp/doc.pdf"], None)

    assert store.last_ingestion_timings[0]["document_id"] == "generated-doc-id"
    assert docs_holder[0].document_id == "generated-doc-id"


@pytest.mark.asyncio
async def test_ingest_documents_allocates_embedding_requests_by_chunk_count():
    settings = SimpleNamespace(ingestion_file_concurrency=1, embedding_batch_size=8)
    store = DocumentStore(MagicMock(), "col", settings)

    def fake_collect(_settings, _file_path, document_id):
        chunks = 1 if document_id == "id-first" else 3
        return [_document(document_id, chunks=chunks)]

    with (
        patch("rag_solution.data_ingestion.ingestion._collect_documents_sync", side_effect=fake_collect),
        patch.object(store, "_embed_documents_batch", side_effect=lambda d: d),
        patch("rag_solution.data_ingestion.ingestion.plan_embedding_request_stats", return_value=(4, 8)),
        patch.object(store, "store_documents_in_vector_store"),
        patch.object(settings, "ingestion_file_concurrency", 2),
    ):
        await store.ingest_documents(["/tmp/first.pdf", "/tmp/second.pdf"], ["id-first", "id-second"])

    first, second = store.last_ingestion_timings
    assert first["embedding_request_count"] == 1
    assert second["embedding_request_count"] == 3
    assert first["embedding_request_count_batch_total"] == 4
    assert second["embedding_request_count_batch_total"] == 4


@pytest.mark.asyncio
async def test_ingest_documents_vector_store_failure_marks_vector_stage():
    settings = SimpleNamespace(ingestion_file_concurrency=1, embedding_batch_size=8)
    store = DocumentStore(MagicMock(), "col", settings)
    docs = [_document("doc-1")]

    async def _fake_process(paths, ids, batch):
        store._record_parse_results(batch, paths[0], ids[0], docs, 1.0)
        return docs

    def _store_fail(_docs):
        raise DocumentStorageError(doc_id="", storage_path="", error_type="storage_failed", message="milvus down")

    with (
        patch.object(store, "_process_files", side_effect=_fake_process),
        patch.object(store, "_embed_documents_batch", return_value=docs),
        patch("rag_solution.data_ingestion.ingestion.plan_embedding_request_stats", return_value=(1, 8)),
        patch.object(store, "store_documents_in_vector_store", side_effect=_store_fail),
        pytest.raises(DocumentStorageError),
    ):
        await store.ingest_documents(["/tmp/doc-1.pdf"], ["doc-1"])

    failed = store.last_ingestion_timings[0]
    assert failed["failed_stage"] == STAGE_VECTOR_STORE
    assert failed["embedding_seconds"] == 0


@pytest.mark.asyncio
async def test_concurrent_parse_failure_marks_only_failed_file():
    settings = SimpleNamespace(ingestion_file_concurrency=2, embedding_batch_size=8)
    store = DocumentStore(MagicMock(), "col", settings)
    batch = IngestionTimingBatch()
    batch.register_file("/tmp/ok.pdf", "id-ok")
    batch.register_file("/tmp/bad.pdf", "id-bad")

    def fake_collect(_settings, file_path, document_id):
        if document_id == "id-bad":
            raise RuntimeError("parse failed on bad")
        return [_document(document_id, chunks=1)]

    with (
        patch("rag_solution.data_ingestion.ingestion._collect_documents_sync", side_effect=fake_collect),
        pytest.raises(RuntimeError, match="parse failed on bad"),
    ):
        await store._process_files(["/tmp/ok.pdf", "/tmp/bad.pdf"], ["id-ok", "id-bad"], batch)

    assert batch.reports["id-bad"].failed_stage == STAGE_DOCLING_CONVERT
    assert batch.reports["id-ok"].failed_stage is None


def test_record_parse_results_prefers_sub_stages_over_inflated_parse_wall():
    batch = IngestionTimingBatch()
    batch.register_file("/tmp/a.pdf", "doc-1")
    store = DocumentStore(MagicMock(), "col", SimpleNamespace())
    doc = _document("doc-1", chunks=1)
    doc.ingestion_timing = {
        "_parse_stages": {"docling_convert_seconds": 1.25, "chunking_seconds": 0.5},
    }
    store._record_parse_results(batch, "/tmp/a.pdf", "doc-1", [doc], 99.0)
    report = batch.reports["doc-1"]
    assert report.docling_convert_seconds == pytest.approx(1.25)
    assert report.chunking_seconds == pytest.approx(0.5)


@pytest.mark.asyncio
async def test_process_files_concurrent_timing_ignores_inflated_parse_wall_when_stages_present():
    settings = SimpleNamespace(ingestion_file_concurrency=2)
    store = DocumentStore(MagicMock(), "col", settings)
    batch = IngestionTimingBatch()
    batch.register_file("/tmp/a.pdf", "doc-1")

    doc = _document("doc-1", chunks=1)
    doc.ingestion_timing = {
        "_parse_stages": {"docling_convert_seconds": 2.0, "chunking_seconds": 0.3},
        "_parse_wall_seconds": 50.0,
    }

    with (
        patch("rag_solution.data_ingestion.ingestion.resolve_ingestion_file_concurrency", return_value=2),
        patch(
            "rag_solution.data_ingestion.ingestion._collect_documents_sync",
            return_value=[doc],
        ),
    ):
        await store._process_files(["/tmp/a.pdf"], ["doc-1"], batch)

    report = batch.reports["doc-1"]
    assert report.docling_convert_seconds == pytest.approx(2.0)
    assert report.chunking_seconds == pytest.approx(0.3)
