"""Acceptance tests: chunk_provenance on live conversation and search API shapes.

Validates the same fields cloud-e2e `search-provenance.js` reads:
top-level `chunk_provenance` on conversation messages, and `metadata.chunk_provenance` on search.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, Mock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import rag_solution.services.search_service as search_service_module
from rag_solution.core.dependencies import (
    get_conversation_service,
    get_current_user,
    get_message_processing_orchestrator,
)
from rag_solution.router.conversation_router import router as conversation_router
from rag_solution.schemas import search_schema
from rag_solution.schemas.conversation_schema import (
    ConversationMessageInput,
    ConversationMessageOutput,
    MessageRole,
    MessageType,
    SessionStatus,
)
from rag_solution.schemas.search_schema import SearchInput, SearchOutput
from rag_solution.services.pipeline.stages.generation_stage import GenerationStage
from rag_solution.services.search_service import SearchService
from vectordbs.data_types import DocumentChunk, DocumentChunkMetadata, QueryResult, Source

search_schema.SearchResult = SearchOutput
sys.modules["rag_solution.schemas.search_schema"].SearchResult = SearchOutput

from rag_solution.services.message_processing_orchestrator import (  # noqa: E402
    MessageProcessingOrchestrator,
)


def assert_e2e_provenance_shape(provenance: dict) -> None:
    """Shape required by cloud-e2e validatePrimarySearch / provenanceFromResponse."""
    for key in ("retrieved", "ranked", "prompt"):
        assert key in provenance, f"missing chunk_provenance.{key}"
        assert isinstance(provenance[key], list), f"chunk_provenance.{key} must be a list"
        assert len(provenance[key]) > 0, f"chunk_provenance.{key} must be non-empty"
        for item in provenance[key]:
            assert isinstance(item, dict)
            assert item.get("chunk_id"), "each provenance entry needs chunk_id"


def sample_chunk_provenance() -> dict:
    base = {
        "chunk_id": "chunk-revenue-1",
        "document_id": "doc-annual-report",
        "page_number": 4,
        "score": 0.92,
        "excerpt": "Total revenue was 1,234 million for the fiscal year.",
    }
    return {
        "retrieved": [dict(base)],
        "ranked": [dict(base)],
        "prompt": [dict(base)],
        "display_source_limit": 5,
    }


def _query_result(chunk_id: str, text: str) -> QueryResult:
    doc_id = str(uuid4())
    return QueryResult(
        chunk=DocumentChunk(
            chunk_id=chunk_id,
            text=text,
            document_id=doc_id,
            metadata=DocumentChunkMetadata(
                source=Source.PDF,
                page_number=1,
                chunk_number=0,
                document_id=doc_id,
            ),
        ),
        score=0.8,
    )


@pytest.mark.api
class TestConversationMessageChunkProvenanceAcceptance:
    """POST /api/conversations/{id}/messages must return chunk_provenance from orchestrator."""

    @pytest.fixture
    def orchestrator(self):
        mock_db = MagicMock()
        settings = MagicMock()
        settings.generation_top_k = 5
        settings.source_excerpt_length = 1000
        repo = MagicMock()
        search = AsyncMock()
        ctx = AsyncMock()
        tokens = AsyncMock()
        llm = MagicMock()
        cot = AsyncMock()
        return (
            MessageProcessingOrchestrator(
                db=mock_db,
                settings=settings,
                conversation_repository=repo,
                search_service=search,
                context_service=ctx,
                token_tracking_service=tokens,
                llm_provider_service=llm,
                chain_of_thought_service=cot,
            ),
            repo,
            search,
            ctx,
            tokens,
            llm,
        )

    @pytest.mark.asyncio
    async def test_orchestrator_process_user_message_returns_chunk_provenance(self, orchestrator):
        orch, repo, search, ctx, tokens, llm = orchestrator
        session_id = uuid4()
        user_id = uuid4()
        collection_id = uuid4()

        session = MagicMock()
        session.id = session_id
        session.user_id = user_id
        session.collection_id = collection_id
        repo.get_session_by_id.return_value = session
        repo.get_messages_by_session.return_value = []
        repo.get_token_usage_by_session.return_value = 0

        from rag_solution.schemas.conversation_schema import ContextMetadata, ConversationContext

        ctx.build_context_from_messages.return_value = ConversationContext(
            session_id=session_id,
            context_window="prior turns",
            relevant_documents=[],
            context_metadata=ContextMetadata(
                extracted_entities=[],
                conversation_topics=[],
                message_count=0,
                context_length=0,
            ),
        )
        ctx.enhance_question_with_context.return_value = "What was revenue?"

        provenance = sample_chunk_provenance()
        search.search.return_value = SearchOutput(
            answer="Revenue was 1,234 million.",
            documents=[],
            query_results=[],
            execution_time=0.5,
            metadata={"cot_used": False, "chunk_provenance": provenance},
        )

        provider = MagicMock()
        provider.client = MagicMock()
        provider.client.tokenize.return_value = {"result": list(range(20))}
        llm.get_user_provider.return_value = provider
        tokens.check_usage_warning = AsyncMock(return_value=None)

        stored = MagicMock()
        stored.id = uuid4()
        stored.session_id = session_id
        stored.content = "Revenue was 1,234 million."
        stored.role = MessageRole.ASSISTANT.value
        stored.message_type = MessageType.ANSWER.value
        stored.token_count = 20
        stored.execution_time = 0.5
        stored.created_at = datetime.now(UTC)
        stored.updated_at = datetime.now(UTC)
        stored.message_metadata = {
            "chunk_provenance": provenance,
            "sources": [],
        }
        repo.create_message.return_value = stored

        message_input = ConversationMessageInput(
            session_id=session_id,
            content="What was revenue?",
            role=MessageRole.USER,
            message_type=MessageType.QUESTION,
            metadata={},
            token_count=10,
        )

        result = await orch.process_user_message(message_input)

        assert result.chunk_provenance is not None
        assert_e2e_provenance_shape(result.chunk_provenance)
        assistant_input = repo.create_message.call_args_list[-1][0][0]
        stored_meta = assistant_input.metadata
        if hasattr(stored_meta, "model_dump"):
            stored_meta = stored_meta.model_dump()
        assert stored_meta.get("chunk_provenance") == provenance

    def test_post_messages_json_includes_top_level_chunk_provenance(self):
        session_id = uuid4()
        user_id = uuid4()
        provenance = sample_chunk_provenance()
        assistant_message = ConversationMessageOutput(
            id=uuid4(),
            session_id=session_id,
            content="Revenue was 1,234 million.",
            role=MessageRole.ASSISTANT,
            message_type=MessageType.ANSWER,
            created_at=datetime.now(UTC),
            chunk_provenance=provenance,
        )

        mock_conversation_service = Mock()
        mock_orchestrator = Mock()
        mock_orchestrator.process_user_message = AsyncMock(return_value=assistant_message)

        from rag_solution.schemas.conversation_schema import ConversationSessionOutput

        session = ConversationSessionOutput(
            id=session_id,
            user_id=user_id,
            collection_id=uuid4(),
            session_name="Test",
            status=SessionStatus.ACTIVE,
            context_window_size=4096,
            max_messages=100,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
            message_count=0,
            is_archived=False,
        )
        mock_conversation_service.get_session = AsyncMock(return_value=session)

        app = FastAPI()
        app.include_router(conversation_router)
        app.dependency_overrides[get_current_user] = lambda: {"uuid": str(user_id)}
        app.dependency_overrides[get_conversation_service] = lambda: mock_conversation_service
        app.dependency_overrides[get_message_processing_orchestrator] = lambda: mock_orchestrator

        client = TestClient(app)
        response = client.post(
            f"/api/conversations/{session_id}/messages",
            json={
                "session_id": str(session_id),
                "content": "What was revenue?",
                "role": MessageRole.USER.value,
                "message_type": MessageType.QUESTION.value,
            },
        )

        assert response.status_code == 201
        body = response.json()
        assert body.get("chunk_provenance") is not None
        assert_e2e_provenance_shape(body["chunk_provenance"])


@pytest.mark.api
class TestSearchChunkProvenanceAcceptance:
    """POST /api/search must expose chunk_provenance under metadata."""

    def test_search_output_metadata_carries_chunk_provenance(self):
        provenance = sample_chunk_provenance()
        output = SearchOutput(
            answer="ok",
            documents=[],
            query_results=[],
            execution_time=0.1,
            metadata={"chunk_provenance": provenance},
        )
        assert output.metadata is not None
        assert_e2e_provenance_shape(output.metadata["chunk_provenance"])

    @pytest.mark.asyncio
    async def test_search_service_copies_pipeline_chunk_provenance_to_metadata(self):
        settings = Mock()
        settings.generation_top_k = 5
        settings.vector_db = "milvus"
        db = Mock()
        service = SearchService(db=db, settings=settings)
        service._pipeline_service = Mock()
        service._chain_of_thought_service = Mock()

        provenance = sample_chunk_provenance()
        from rag_solution.services.pipeline.search_context import SearchContext

        user_id = uuid4()
        collection_id = uuid4()
        search_input = SearchInput(
            question="revenue?",
            user_id=user_id,
            collection_id=collection_id,
        )
        result_context = SearchContext(search_input=search_input, user_id=user_id, collection_id=collection_id)
        result_context.generated_answer = "answer"
        result_context.metadata = {"chunk_provenance": provenance}
        result_context.document_metadata = []
        result_context.query_results = []
        result_context.execution_time = 0.2

        mock_executor = MagicMock()
        mock_executor.add_stage = Mock()
        mock_executor.get_stage_names.return_value = []
        mock_executor.execute = AsyncMock(return_value=result_context)

        with patch.object(search_service_module, "PipelineExecutor", return_value=mock_executor):
            output = await service._search_with_pipeline(search_input)

        assert output.metadata is not None
        assert_e2e_provenance_shape(output.metadata["chunk_provenance"])
        assert output.metadata["chunk_provenance"]["display_source_limit"] == 5


@pytest.mark.api
class TestExcludeChunkIdsAcceptance:
    """exclude_chunk_ids in config_metadata must filter prompt provenance."""

    def test_generation_stage_records_excluded_chunk_ids(self):
        keep = _query_result("keep-me", "Revenue 1,234")
        drop = _query_result("drop-me", "noise")

        user_id = uuid4()
        collection_id = uuid4()
        search_input = SearchInput(
            question="revenue?",
            user_id=user_id,
            collection_id=collection_id,
            config_metadata={"exclude_chunk_ids": ["drop-me"]},
        )
        from rag_solution.services.pipeline.search_context import SearchContext

        context = SearchContext(search_input=search_input, user_id=user_id, collection_id=collection_id)
        context.query_results = [keep, drop]

        stage = GenerationStage(Mock())
        stage._apply_chunk_exclusions(context)
        stage._record_prompt_chunks(context, [keep])

        prov = context.metadata.get("chunk_provenance") or {}
        prompt_ids = {c["chunk_id"] for c in prov.get("prompt", [])}
        assert "drop-me" not in prompt_ids
        assert "keep-me" in prompt_ids
        assert "drop-me" in (prov.get("excluded_chunk_ids") or [])
