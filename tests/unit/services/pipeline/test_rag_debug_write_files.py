"""RAG_DEBUG_WRITE_FILES gates temp debug file writes in pipeline code."""

import tempfile
from unittest.mock import Mock

import pytest

from rag_solution.services.pipeline.stages.retrieval_stage import RetrievalStage
from rag_solution.services.pipeline_service import PipelineService


@pytest.mark.unit
def test_pipeline_service_debug_chunks_not_written_by_default(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))

    service = Mock()
    service.settings = Mock(spec=[])  # no rag_debug_write_files

    PipelineService._log_retrieved_chunks_to_file(service, "query", "collection", [], "retrieval")

    assert list(tmp_path.rglob("*.txt")) == []


@pytest.mark.unit
def test_pipeline_service_debug_chunks_written_when_enabled(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))

    service = Mock()
    service.settings = Mock()
    service.settings.rag_debug_write_files = True

    PipelineService._log_retrieved_chunks_to_file(service, "query", "collection", [], "retrieval")

    files = list(tmp_path.rglob("chunks_retrieval_*.txt"))
    assert len(files) == 1
    assert files[0].read_text(encoding="utf-8").startswith("=" * 80)


@pytest.mark.unit
def test_retrieval_stage_params_not_written_by_default(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))

    pipeline_service = Mock()
    pipeline_service.settings = Mock(spec=[])
    stage = RetrievalStage(pipeline_service)

    stage._log_retrieval_params("query", "collection-id", 5)

    assert list(tmp_path.rglob("retrieval_params_*.txt")) == []


@pytest.mark.unit
def test_retrieval_stage_params_written_when_enabled(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))

    pipeline_service = Mock()
    pipeline_service.settings = Mock()
    pipeline_service.settings.rag_debug_write_files = True
    stage = RetrievalStage(pipeline_service)

    stage._log_retrieval_params("query", "collection-id", 5)

    files = list(tmp_path.rglob("retrieval_params_*.txt"))
    assert len(files) == 1
    assert "RETRIEVAL STAGE" in files[0].read_text(encoding="utf-8")
