"""Unit tests for bounded concurrent document parsing (#869)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from rag_solution.data_ingestion.ingestion import (
    DocumentStore,
    resolve_ingestion_file_concurrency,
)
from rag_solution.data_ingestion.ingestion_timing import IngestionTimingBatch
from vectordbs.data_types import Document

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("configured", "file_count", "expected"),
    [
        (1, 4, 1),
        (2, 4, 2),
        (8, 2, 2),  # Cap at file count
        (0, 3, 1),  # Invalid → fail closed to sequential
        (-2, 3, 1),
        ("2", 3, 2),
        ("nope", 3, 1),
        (None, 3, 1),
    ],
)
def test_resolve_ingestion_file_concurrency(configured, file_count, expected):
    settings = SimpleNamespace(ingestion_file_concurrency=configured)
    assert resolve_ingestion_file_concurrency(settings, file_count) == expected


def test_resolve_ingestion_file_concurrency_missing_attr():
    assert resolve_ingestion_file_concurrency(SimpleNamespace(), 2) == 1


def test_resolve_ingestion_file_concurrency_empty_batch():
    settings = SimpleNamespace(ingestion_file_concurrency=4)
    assert resolve_ingestion_file_concurrency(settings, 0) == 1


@pytest.mark.asyncio
async def test_process_files_sequential_uses_single_processor():
    settings = SimpleNamespace(ingestion_file_concurrency=1)
    store = DocumentStore(MagicMock(), "col", settings)
    docs = [Document(name="a.pdf", document_id="d1", chunks=[], path="/tmp/a.pdf")]

    processor = MagicMock()

    async def _gen(_path, _doc_id):
        for doc in docs:
            yield doc

    processor.process_document = _gen

    with (
        patch("rag_solution.data_ingestion.ingestion.multiprocessing.Manager") as mock_manager,
        patch("rag_solution.data_ingestion.ingestion.DocumentProcessor", return_value=processor) as mock_proc,
        patch("rag_solution.data_ingestion.ingestion.IdentityService.generate_document_id", return_value="d1"),
    ):
        mock_manager.return_value.__enter__.return_value = MagicMock()
        result = await store._process_files(["/tmp/a.pdf"], ["d1"], IngestionTimingBatch())

    assert result == docs
    mock_proc.assert_called_once()


@pytest.mark.asyncio
async def test_process_files_concurrent_preserves_order_and_isolates_processors():
    settings = SimpleNamespace(ingestion_file_concurrency=2)
    store = DocumentStore(MagicMock(), "col", settings)

    def fake_collect(_settings, file_path, document_id):
        return [
            Document(
                name=file_path.rsplit("/", 1)[-1],
                document_id=document_id,
                chunks=[],
                path=file_path,
            )
        ]

    with patch(
        "rag_solution.data_ingestion.ingestion._collect_documents_sync",
        side_effect=fake_collect,
    ) as mock_collect:
        result = await store._process_files(
            ["/tmp/first.pdf", "/tmp/second.pdf"],
            ["id-first", "id-second"],
            IngestionTimingBatch(),
        )

    assert [doc.document_id for doc in result] == ["id-first", "id-second"]
    assert [doc.path for doc in result] == ["/tmp/first.pdf", "/tmp/second.pdf"]
    assert mock_collect.call_count == 2


@pytest.mark.asyncio
async def test_process_files_concurrent_propagates_worker_errors():
    settings = SimpleNamespace(ingestion_file_concurrency=2)
    store = DocumentStore(MagicMock(), "col", settings)

    def boom(_settings, file_path, _document_id):
        raise RuntimeError(f"parse failed: {file_path}")

    with (
        patch("rag_solution.data_ingestion.ingestion._collect_documents_sync", side_effect=boom),
        pytest.raises(RuntimeError, match="parse failed"),
    ):
        await store._process_files(["/tmp/a.pdf", "/tmp/b.pdf"], ["a", "b"], IngestionTimingBatch())


def test_settings_reject_non_positive_ingestion_concurrency():
    from core.config import Settings

    with pytest.raises(ValueError, match="INGESTION_FILE_CONCURRENCY"):
        Settings(INGESTION_FILE_CONCURRENCY=0)