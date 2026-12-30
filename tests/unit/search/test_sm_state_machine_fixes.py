"""Regression tests for SM-01/02/03/05/08 (owning slices 2e/2f/3a/3b/3c/4b)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.config import Settings
from rag_solution.core.dependencies import AuthenticatedUser, require_collection_access_for_search
from rag_solution.file_management.database import Base
from rag_solution.generation.reasoning_adapter import ProviderCompletion, ReasoningAdapter
from rag_solution.models.conversation import ConversationMessage, ConversationSession
from rag_solution.repository.conversation_repository import ConversationRepository
from rag_solution.schemas.collection_schema import CollectionStatus
from rag_solution.schemas.conversation_schema import ConversationMessageInput, MessageRole, MessageType
from rag_solution.schemas.search_schema import SearchInput
from rag_solution.search.conversation_history import QAPair
from rag_solution.search.model_profile import GenerationMode, local_fixture_profile
from rag_solution.search.no_evidence import NO_EVIDENCE_ANSWER
from rag_solution.search.pipeline import PipelineRequest, SearchPipeline
from rag_solution.search.pipeline_config import RagPipelineConfig
from rag_solution.search.response_schema import SearchResponse
from rag_solution.services.pipeline.pipeline_executor import PipelineExecutor
from rag_solution.services.pipeline.search_context import SearchContext
from rag_solution.services.pipeline.base_stage import BaseStage, StageResult
from rag_solution.services.pipeline.stages.follow_up_rewrite_stage import FollowUpRewriteStage
from rag_solution.services.pipeline.stages.generation_stage import GenerationStage
from vectordbs.data_types import DocumentChunk, DocumentChunkMetadata, QueryResult, Source

pytestmark = pytest.mark.unit


def _make_sqlite_session():
    engine = create_engine("sqlite:///:memory:")
    from rag_solution.models.collection import Collection
    from rag_solution.models.user import User

    Base.metadata.create_all(
        engine,
        tables=[User.__table__, Collection.__table__, ConversationSession.__table__, ConversationMessage.__table__],
    )
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)()


def test_sm01_zero_retrieval_ends_txn_and_save_turn_succeeds() -> None:
    """SM-01: zero-hit GenerationStage releases the read txn so save_turn can begin()."""
    db = _make_sqlite_session()
    user_id = uuid4()
    coll_id = uuid4()
    sess = ConversationSession(
        user_id=user_id,
        collection_id=coll_id,
        session_name="SM-01",
        status="active",
        is_archived=False,
    )
    db.add(sess)
    db.commit()
    session_id = sess.id
    db.rollback()

    _ = db.query(ConversationSession).filter(ConversationSession.id == session_id).first()
    assert db.in_transaction()

    stage = GenerationStage(SimpleNamespace(db=db, settings=Settings()))
    ctx = SearchContext(
        search_input=SearchInput(question="obscure", collection_id=coll_id, user_id=user_id),
        user_id=user_id,
        collection_id=coll_id,
        model_profile=local_fixture_profile(4096),
    )
    ctx.query_results = []
    ctx.pipeline_id = uuid4()

    stage_res = asyncio.run(stage.execute(ctx))
    assert stage_res.success is True
    assert stage_res.context.generated_answer == NO_EVIDENCE_ANSWER
    assert db.in_transaction() is False

    repo = ConversationRepository(db)
    out = repo.save_turn(
        session_id,
        ConversationMessageInput(
            session_id=session_id,
            content="obscure",
            role=MessageRole.USER,
            message_type=MessageType.QUESTION,
        ),
        SearchResponse(answer=NO_EVIDENCE_ANSWER, sources=[], execution_time=0.01),
    )
    assert out.content == NO_EVIDENCE_ANSWER
    db.close()


def test_sm01b_full_pipeline_zero_hit_leaves_db_idle() -> None:
    db = _make_sqlite_session()
    user_id, coll_id, pipe_id = uuid4(), uuid4(), uuid4()
    sess = ConversationSession(
        user_id=user_id, collection_id=coll_id, session_name="SM-01b", status="active", is_archived=False
    )
    db.add(sess)
    db.commit()
    session_id = sess.id
    db.rollback()

    def _get_default_pipeline(_uid):
        db.query(ConversationSession).filter(ConversationSession.id == session_id).first()
        return SimpleNamespace(id=pipe_id)

    pipeline_service = MagicMock()
    pipeline_service.settings = Settings()
    pipeline_service.db = db
    pipeline_service.get_default_pipeline.side_effect = _get_default_pipeline
    pipeline_service.retrieve_documents_by_id.return_value = []
    pipeline_service.generate_document_metadata.return_value = []

    search_service = MagicMock()
    search_service.build_output_from_context.return_value = SimpleNamespace(
        answer=NO_EVIDENCE_ANSWER, sources=[], chunk_provenance=[]
    )
    pipe = SearchPipeline(settings=Settings(), pipeline_service=pipeline_service, search_service=search_service)
    cfg = RagPipelineConfig.from_profile(local_fixture_profile(4096))
    cfg.rerank = None
    resp = asyncio.run(
        pipe.run(
            PipelineRequest(
                question="zero matches",
                collection_id=coll_id,
                user_id=user_id,
                session_id=session_id,
                generation_mode=GenerationMode.fast,
            ),
            cfg,
        )
    )
    assert resp.answer == NO_EVIDENCE_ANSWER
    assert db.in_transaction() is False
    db.close()


def test_sm02_pipeline_executor_halts_before_generation_on_rewrite_failure() -> None:
    """SM-02: first failed stage stops the executor; Generation LLM is not called."""
    user_id, coll_id, pipe_id = uuid4(), uuid4(), uuid4()
    llm_calls: list[str] = []

    class _BoomRewriter:
        def rewrite(self, prompt: str) -> str:
            raise RuntimeError("rewrite model timed out")

    class _SpyProvider:
        def generate_text(self, **kwargs):
            llm_calls.append(kwargs["prompt"])
            return "should not run [S1]"

    chunk = QueryResult(
        chunk=DocumentChunk(
            chunk_id="c1",
            document_id=str(uuid4()),
            text="IBM 2025 revenue was $67,535 million.",
            metadata=DocumentChunkMetadata(source=Source.PDF, document_id=str(uuid4()), page_number=10),
        ),
        score=0.95,
    )
    pipeline_service = MagicMock()
    pipeline_service.settings = Settings()
    pipeline_service.db = None
    pipeline_service.query_rewriter = _BoomRewriter()
    pipeline_service.get_default_pipeline.return_value = SimpleNamespace(id=pipe_id)
    pipeline_service.retrieve_documents_by_id.return_value = [chunk]
    pipeline_service.generate_document_metadata.return_value = []
    pipeline_service._validate_configuration.return_value = (
        SimpleNamespace(id=pipe_id),
        SimpleNamespace(max_new_tokens=128, temperature=0.0, top_p=1.0),
        _SpyProvider(),
    )
    pipeline_service._get_templates.return_value = (
        SimpleNamespace(template_format="EVIDENCE:\n{context}\nQUESTION:\n{question}", context_strategy=None),
        None,
    )
    pipe = SearchPipeline(settings=Settings(), pipeline_service=pipeline_service, search_service=MagicMock())
    cfg = RagPipelineConfig.from_profile(local_fixture_profile(4096))
    cfg.rerank = None
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            pipe.run(
                PipelineRequest(
                    question="And the year before?",
                    collection_id=coll_id,
                    user_id=user_id,
                    history_pairs=[QAPair(user="IBM 2025 revenue?", assistant="$67,535M")],
                    generation_mode=GenerationMode.fast,
                ),
                cfg,
            )
        )
    assert exc_info.value.status_code == 500
    assert "rewrite model timed out" in exc_info.value.detail
    assert llm_calls == []


def test_sm02_executor_does_not_run_later_stages_after_failure() -> None:
    class FailStage(BaseStage):
        async def execute(self, context: SearchContext) -> StageResult:
            return StageResult(success=False, context=context, error="boom")

    class LaterStage(BaseStage):
        async def execute(self, context: SearchContext) -> StageResult:
            context.add_metadata("later_ran", True)
            return StageResult(success=True, context=context)

    ctx = SearchContext(
        search_input=SearchInput(question="q", collection_id=uuid4(), user_id=uuid4()),
        user_id=uuid4(),
        collection_id=uuid4(),
    )
    result = asyncio.run(PipelineExecutor([FailStage("fail"), LaterStage("later")]).execute(ctx))
    assert "later_ran" not in result.metadata
    assert any("boom" in err for err in result.errors)



