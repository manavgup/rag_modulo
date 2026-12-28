"""Regression tests: document ingestion must not starve the FastAPI event loop (#868).

During overnight E2E runs, GET /api/collections/{id} timed out at 180s while PDFs were
ingested because sync Docling convert and embedding HTTP ran on the async event loop.
These tests assert concurrent awaits stay responsive while that sync work runs.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from unittest.mock import MagicMock, Mock, patch

import pytest

from core.config import Settings
from rag_solution.data_ingestion.docling_processor import DoclingProcessor
from rag_solution.data_ingestion.ingestion import DocumentStore
from vectordbs.data_types import Document, DocumentChunk, DocumentMetadata

pytestmark = pytest.mark.unit

# Sync work longer than the status-poll budget; if it ran on the loop, polls would stall.
_BLOCKING_SECONDS = 0.35
_STATUS_POLL_BUDGET_SECONDS = 0.15


def _sample_document(document_id: str = "doc-1") -> Document:
    return Document(
        name="sample.pdf",
        document_id=document_id,
        chunks=[DocumentChunk(document_id=document_id, chunk_id="chunk-1", text="hello")],
        path="/tmp/sample.pdf",
        metadata=DocumentMetadata(document_name="sample.pdf"),
    )


@pytest.fixture
def mock_settings() -> Mock:
    settings = Mock(spec=Settings)
    settings.min_chunk_size = 100
    settings.max_chunk_size = 300
    settings.chunk_overlap = 10
    settings.chunking_strategy = "sentence"
    settings.chunking_max_tokens = 400
    settings.chunking_tokenizer_model = "ibm-granite/granite-embedding-english-r2"
    settings.semantic_threshold = 0.5
    settings.docling_contextualize_chunks = False
    return settings


async def _status_poll_latency() -> float:
    """Simulate a lightweight status endpoint await (needs a free event loop)."""
    start = time.perf_counter()
    await asyncio.sleep(0.01)
    return time.perf_counter() - start


@pytest.mark.asyncio
async def test_docling_process_keeps_event_loop_responsive(mock_settings: Mock) -> None:
    """Docling convert/chunk runs in a worker thread so concurrent awaits stay fast."""

    def slow_process_sync(_file_path: str, document_id: str) -> Document:
        time.sleep(_BLOCKING_SECONDS)
        return _sample_document(document_id)

    with (
        patch("rag_solution.data_ingestion.docling_processor.DocumentConverter"),
        patch("rag_solution.data_ingestion.docling_processor.AutoTokenizer") as mock_tokenizer_cls,
        patch("rag_solution.data_ingestion.docling_processor.HybridChunker"),
    ):
        mock_tokenizer_cls.from_pretrained.return_value = Mock()
        processor = DoclingProcessor(mock_settings)

        with patch.object(processor, "_process_document_sync", side_effect=slow_process_sync):

            async def collect_document() -> Document:
                docs: list[Document] = []
                async for doc in processor.process("/tmp/sample.pdf", "doc-1"):
                    docs.append(doc)
                assert len(docs) == 1
                return docs[0]

            process_task = asyncio.create_task(collect_document())
            # Let the worker thread enter the blocking sync call
            await asyncio.sleep(0.05)

            latencies = [await _status_poll_latency() for _ in range(5)]
            document = await process_task

    assert document.document_id == "doc-1"
    assert max(latencies) < _STATUS_POLL_BUDGET_SECONDS, (
        f"status polls stalled during Docling process: max={max(latencies):.3f}s "
        f"(budget={_STATUS_POLL_BUDGET_SECONDS}s); sync work likely ran on the event loop"
    )


@pytest.mark.asyncio
async def test_ingest_documents_keeps_event_loop_responsive(mock_settings: Mock) -> None:
    """Embedding + vector store writes run off the loop so status polls stay responsive."""
    vector_store = MagicMock()
    store = DocumentStore(vector_store, "test_collection", mock_settings)

    def slow_embed(documents: list[Document]) -> list[Document]:
        time.sleep(_BLOCKING_SECONDS)
        return documents

    def slow_store(_documents: list[Document]) -> None:
        time.sleep(0.05)

    async def fake_process_document(_file_path: str, document_id: str) -> AsyncIterator[Document]:
        yield _sample_document(document_id)

    with (
        patch("rag_solution.data_ingestion.ingestion.DocumentProcessor") as mock_processor_cls,
        patch("rag_solution.data_ingestion.ingestion.multiprocessing") as mock_mp,
        patch.object(store, "_embed_documents_batch", side_effect=slow_embed),
        patch.object(store, "store_documents_in_vector_store", side_effect=slow_store),
    ):
        mock_mp.Manager.return_value.__enter__.return_value = MagicMock()
        mock_processor_cls.return_value.process_document = fake_process_document

        ingest_task = asyncio.create_task(store.ingest_documents(["/tmp/sample.pdf"], ["doc-1"]))
        await asyncio.sleep(0.05)

        latencies = [await _status_poll_latency() for _ in range(5)]
        result = await ingest_task

    assert len(result) == 1
    assert result[0].document_id == "doc-1"
    assert max(latencies) < _STATUS_POLL_BUDGET_SECONDS, (
        f"status polls stalled during ingest: max={max(latencies):.3f}s "
        f"(budget={_STATUS_POLL_BUDGET_SECONDS}s); sync embed/store likely ran on the event loop"
    )
