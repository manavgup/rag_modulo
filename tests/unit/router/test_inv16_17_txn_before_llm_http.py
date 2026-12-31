"""INV-16/17: HTTP chat closes DB txn before LLM; save_turn succeeds on shared session."""

from __future__ import annotations

from datetime import UTC, datetime

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from rag_solution.core.dependencies import (
    AuthenticatedUser,
    get_collection_service,
    get_conversation_repository,
    get_current_user,
    get_db,
    get_search_pipeline,
    require_authenticated_user,
    require_owned_session,
)
from rag_solution.schemas.collection_schema import CollectionOutput, CollectionStatus
from rag_solution.models.conversation import ConversationMessage, ConversationSession
from rag_solution.repository.conversation_repository import ConversationRepository
from rag_solution.router.conversation_router import router as conversation_router
from rag_solution.schemas.search_schema import SearchInput
from rag_solution.search.response_schema import SearchResponse
from rag_solution.services.pipeline.search_context import SearchContext
from rag_solution.services.pipeline.stages.generation_stage import GenerationStage
from rag_solution.services.pipeline_service import PipelineService
from vectordbs.data_types import DocumentChunk, QueryResult

pytestmark = pytest.mark.unit


def _sqlite_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    from rag_solution.models.collection import Collection
    from rag_solution.models.conversation import ConversationSummary
    from rag_solution.models.user import User

    for tbl in (
        User.__table__,
        Collection.__table__,
        ConversationSession.__table__,
        ConversationMessage.__table__,
        ConversationSummary.__table__,
    ):
        tbl.create(engine, checkfirst=True)
    return engine


def test_inv16_17_http_shared_session_txn_closed_before_llm_and_save_turn() -> None:
    """Real PipelineService on the request DB session; HTTP POST then save_turn."""
    engine = _sqlite_engine()
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = session_factory()
    sid, uid, cid = uuid4(), uuid4(), uuid4()
    db.add(ConversationSession(id=sid, user_id=uid, collection_id=cid, session_name="s"))
    db.commit()

    settings = SimpleNamespace(
        search_model_profile="local_fixture",
        max_context_length=512,
        vector_db="milvus",
        rag_debug_write_files=False,
    )
    # Real PipelineService instance sharing the HTTP request session.
    pipeline_service = PipelineService.__new__(PipelineService)
    pipeline_service.db = db
    pipeline_service.settings = settings
    pipeline_service.query_rewriter = None

    txn_open_during_llm: list[bool] = []

    class FakeProvider:
        def generate_text(self, *, user_id, prompt, model_parameters, request_options=None):
            txn_open_during_llm.append(db.in_transaction())
            return "IBM 2025 revenue was $67,535M [S1]."

    def fake_validate(pipeline_id, user_id):
        # Same path as production: SQL on the shared session re-opens a transaction.
        db.query(ConversationSession).filter_by(id=sid).first()
        return (SimpleNamespace(), SimpleNamespace(), FakeProvider())

    def fake_templates(user_id):
        db.query(ConversationSession).filter_by(id=sid).first()
        return (
            SimpleNamespace(
                template_format="EVIDENCE:\n{context}\nQUESTION:\n{question}",
                context_strategy=None,
            ),
            None,
        )

    pipeline_service._validate_configuration = fake_validate  # type: ignore[method-assign]
    pipeline_service._get_templates = fake_templates  # type: ignore[method-assign]

    async def run_generation_only(request, cfg):
        """Exercise real GenerationStage + PipelineService on the shared HTTP db session."""
        context = SearchContext(
            search_input=SearchInput(
                question=request.question,
                collection_id=request.collection_id,
                user_id=request.user_id,
                generation_mode=request.generation_mode,
                config_metadata={"history_pairs": [p.model_dump() for p in request.history_pairs]},
            ),
            user_id=request.user_id,
            collection_id=request.collection_id,
            model_profile=cfg.profile,
        )
        context.pipeline_id = uuid4()
        context.query_results = [
            QueryResult(
                chunk=DocumentChunk(
                    chunk_id="c1",
                    text="IBM 2025 revenue was $67,535M.",
                    document_id=str(uuid4()),
                ),
                score=0.9,
            )
        ]
        context.document_metadata = []
        stage = GenerationStage(pipeline_service)
        result = await stage.execute(context)
        assert result.success is True
        return SearchResponse(
            answer=context.generated_answer,
            sources=[],
            chunk_provenance=[],
            rewritten_question=context.rewritten_query,
            generation_mode=request.generation_mode,
            execution_time=0.01,
        )

    repo = ConversationRepository(db)
    session_row = db.get(ConversationSession, sid)

    app = FastAPI()
    app.include_router(conversation_router)

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: {"uuid": str(uid)}
    app.dependency_overrides[require_authenticated_user] = lambda: AuthenticatedUser(user_id=uid)
    app.dependency_overrides[require_owned_session] = lambda: session_row
    app.dependency_overrides[get_conversation_repository] = lambda: repo
    app.dependency_overrides[get_search_pipeline] = lambda: SimpleNamespace(
        settings=settings,
        run=run_generation_only,
    )
    now = datetime.now(UTC)
    app.dependency_overrides[get_collection_service] = lambda: SimpleNamespace(
        get_collection=lambda _cid: CollectionOutput(
            id=cid,
            name="ready",
            vector_db_name="ready_vdb",
            is_private=False,
            created_at=now,
            updated_at=now,
            status=CollectionStatus.COMPLETED,
            files=[],
            user_ids=[],
        )
    )

    client = TestClient(app)
    # Router ends the read txn before pipeline.run (spec §9).
    response = client.post(
        f"/api/conversations/{sid}/messages",
        json={
            "session_id": str(sid),
            "role": "user",
            "message_type": "question",
            "content": "Revenue?",
        },
    )
    assert response.status_code == 201, response.text
    # INV-16: no open transaction while provider.generate_text ran.
    assert txn_open_during_llm == [False]
    # INV-17: save_turn succeeded (would 500 with "transaction already begun" otherwise).
    assert "67,535" in response.json()["content"] or "revenue" in response.json()["content"].lower()
    rows = db.query(ConversationMessage).filter_by(session_id=sid).all()
    assert len(rows) == 2
    db.close()
    engine.dispose()
