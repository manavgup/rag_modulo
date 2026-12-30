"""Behavioral contracts C06/G02 against the existing production entry points.

Only external adapters are replaced.  The repository, database transaction,
search service, stage executor, prompt assembly and generation orchestration
execute real application code.
"""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from core.config import Settings
from rag_solution.models import Base, Collection, ConversationMessage, ConversationSession, ConversationSummary, User
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.repository.conversation_repository import ConversationRepository
from rag_solution.schemas.collection_schema import CollectionStatus
from rag_solution.schemas.conversation_schema import ConversationMessageInput, MessageRole, MessageType
from rag_solution.schemas.llm_parameters_schema import LLMParametersInput
from rag_solution.schemas.prompt_template_schema import PromptTemplateOutput, PromptTemplateType
from rag_solution.schemas.search_schema import SearchInput, SearchOutput
from rag_solution.search.response_schema import SearchResponse
from rag_solution.services.pipeline_service import PipelineService
from rag_solution.services.prompt_template_service import PromptTemplateService
from rag_solution.services.search_service import SearchService
from vectordbs.data_types import DocumentChunkMetadata, DocumentChunkWithScore, QueryResult, Source

pytestmark = pytest.mark.unit


class OrphanedUserMessageError(AssertionError):
    """The attempted turn committed its user message despite assistant-insert failure."""


class PromptEvidenceMismatchError(AssertionError):
    """The returned evidence contract does not identify actual prompt-included chunks."""


class UnsupportedCitationError(AssertionError):
    """The answer retains a citation to evidence excluded from its prompt."""


@pytest.fixture
def spec_atomicity_db():
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    tables = [LLMProvider, User, Collection, ConversationSession, ConversationMessage, ConversationSummary]
    Base.metadata.create_all(engine, tables=[m.__table__ for m in tables])
    uid, cid, sid = uuid4(), uuid4(), uuid4()
    with Session(engine) as db:
        db.add_all(
            [
                User(id=uid, ibm_id="fixture", email="fixture@example.test", name="Fixture"),
                Collection(id=cid, name="Atlas", vector_db_name="atlas", status=CollectionStatus.COMPLETED),
                ConversationSession(id=sid, user_id=uid, collection_id=cid, session_name="Fixture"),
            ]
        )
        db.commit()
    try:
        yield engine, uid, cid, sid
    finally:
        engine.dispose()


async def _submit_turn(engine, uid, sid):
    """HTTP-level C06: POST /api/conversations/{id}/messages through the thin chat route."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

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
    from rag_solution.router.conversation_router import router as conversation_router
    from rag_solution.search.model_profile import GenerationMode
    from rag_solution.search.response_schema import SearchResponse as PipelineSearchResponse

    with Session(engine) as db:
        repo = ConversationRepository(db)
        session = db.get(ConversationSession, sid)

        class _Pipeline:
            settings = SimpleNamespace(max_context_length=1024, search_model_profile="local_fixture")
            search_service = SimpleNamespace(
                _validate_collection_access=lambda *a, **k: None,
            )

            async def run(self, request, cfg):  # noqa: ARG002
                return PipelineSearchResponse(
                    answer="Grounded fixture answer",
                    sources=[],
                    chunk_provenance=[],
                    generation_mode=GenerationMode.fast,
                    execution_time=0.1,
                )

        app = FastAPI()
        app.include_router(conversation_router)

        def override_db():
            yield db

        coll = SimpleNamespace(id=session.collection_id, status=CollectionStatus.COMPLETED)
        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = lambda: {"uuid": str(uid)}
        app.dependency_overrides[require_authenticated_user] = lambda: AuthenticatedUser(user_id=uid)
        app.dependency_overrides[require_owned_session] = lambda: session
        app.dependency_overrides[get_conversation_repository] = lambda: repo
        app.dependency_overrides[get_search_pipeline] = lambda: _Pipeline()
        app.dependency_overrides[get_collection_service] = lambda: SimpleNamespace(
            get_collection=lambda _cid: coll,
            user_can_query=lambda *_a, **_k: True,
        )

        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.post(
                f"/api/conversations/{sid}/messages",
                json={
                    "session_id": str(sid),
                    "role": "user",
                    "message_type": "question",
                    "content": "Fixture question?",
                },
            )
        if response.status_code >= 400:
            raise HTTPException(status_code=response.status_code, detail=response.text)
        body = response.json()
        return SimpleNamespace(content=body.get("content", ""), raw=body)


def _committed_turn(engine, sid):
    # Observe the durable rows in a fresh ORM session, not in the request identity map.
    with Session(engine) as reader:
        rows = reader.scalars(
            select(ConversationMessage)
            .where(ConversationMessage.session_id == sid)
            .order_by(ConversationMessage.created_at)
        )
        return [(r.role, r.content) for r in rows]


class TestAtomicTurn:
    @pytest.mark.asyncio
    async def test_successful_turn_commits_both_messages(self, spec_atomicity_db):
        engine, uid, _, sid = spec_atomicity_db
        response = await _submit_turn(engine, uid, sid)
        assert response.content == "Grounded fixture answer"
        assert _committed_turn(engine, sid) == [
            ("user", "Fixture question?"),
            ("assistant", "Grounded fixture answer"),
        ]

    @pytest.mark.asyncio
    async def test_failed_assistant_insert_rolls_back_user_message(self, spec_atomicity_db):
        engine, uid, _, sid = spec_atomicity_db
        # Real database failure, not a mocked save_turn or transaction.
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "CREATE TRIGGER reject_assistant BEFORE INSERT ON conversation_messages "
                "WHEN NEW.role = 'assistant' BEGIN SELECT RAISE(ABORT, 'spec-c06-assistant-insert-failure'); END"
            )

        failures = []

        @event.listens_for(engine, "handle_error")
        def observe_database_failure(context):
            if "spec-c06-assistant-insert-failure" in str(context.original_exception):
                failures.append(str(context.original_exception))

        try:
            await _submit_turn(engine, uid, sid)
            pytest.fail("assistant-insert failure should not return successfully")
        except HTTPException as exc:
            assert 400 <= exc.status_code < 600
        # The DB fault must actually occur; do not rely on exposing SQL errors to clients.
        assert len(failures) == 1
        assert _committed_turn(engine, sid) == []


async def _search_with_capped_context(spec_atomicity_db, answer):
    engine, uid, cid, _ = spec_atomicity_db
    kept = "Atlas 2024 revenue was CAD 47.2 million. INCLUDED_EVIDENCE_ALPHA."
    dropped = "Atlas 2023 revenue was CAD 39.8 million. OMITTED_EVIDENCE_BETA."
    results = [
        QueryResult(
            chunk=DocumentChunkWithScore(
                chunk_id=chunk_id,
                document_id=document_id,
                text=body,
                metadata=DocumentChunkMetadata(source=Source.PDF, document_id=document_id, page_number=page),
            ),
            score=score,
        )
        for chunk_id, document_id, body, page, score in (
            ("atlas-a", "atlas-doc-a", kept, 4, 0.99),
            ("atlas-b", "atlas-doc-b", dropped, 7, 0.50),
        )
    ]
    now = datetime.now(UTC)
    template = PromptTemplateOutput(
        id=uuid4(),
        user_id=uid,
        name="Capped evidence fixture",
        template_type=PromptTemplateType.RAG_QUERY,
        template_format="{context}\nQuestion: {question}",
        input_variables={"context": "str", "question": "str"},
        context_strategy={"max_chunks": 1},
        created_at=now,
        updated_at=now,
    )

    with Session(engine) as db:
        settings = MagicMock(spec=Settings)
        settings.vector_db = "milvus"
        settings.number_of_results = 2
        settings.rag_debug_write_files = False
        settings.runtime_eval = False
        settings.rag_prompt_template = "{context}\nQuestion: {question}"
        settings.search_model_profile = "local_fixture"
        settings.max_context_length = 4096
        prompt_service = PromptTemplateService(db)
        # Configuration repository reads are controlled. apply_context_strategy and format_context are real.
        prompt_service.repository = MagicMock()
        prompt_service.repository.get_by_id.return_value = template
        prompt_service.repository.get_by_user_id_and_type.return_value = [template]
        provider = MagicMock()
        provider.generate_text.return_value = answer
        with patch("rag_solution.services.pipeline_service.VectorStoreFactory.get_datastore", return_value=MagicMock()):
            pipeline = PipelineService(db, settings, prompt_template_service=prompt_service)
        pipeline_id = uuid4()
        pipeline._file_management_service = MagicMock()
        pipeline._file_management_service.get_files_by_collection.return_value = [
            SimpleNamespace(document_id="atlas-doc-a", filename="atlas-a.pdf", metadata=None),
            SimpleNamespace(document_id="atlas-doc-b", filename="atlas-b.pdf", metadata=None),
        ]
        search = SearchService(db, settings, pipeline_service=pipeline)
        search._collection_service = MagicMock()
        search._collection_service.get_collection.return_value = SimpleNamespace(
            id=cid, status=CollectionStatus.COMPLETED, is_private=False
        )
        search._chain_of_thought_service = MagicMock()
        # External retrieval/configuration lookup only: real SearchService and every stage still run.
        pipeline.get_default_pipeline = MagicMock(return_value=SimpleNamespace(id=pipeline_id))
        pipeline._validate_configuration = MagicMock(
            return_value=(SimpleNamespace(), LLMParametersInput(name="spec", user_id=uid), provider)
        )

        def _bind(context):
            context.pipeline_id = pipeline_id
            context.llm_parameters = LLMParametersInput(name="spec", user_id=uid)
            context.llm_provider = provider
            context.rag_template = template

        pipeline.bind_search_config = _bind
        pipeline.retrieve_documents_by_id = MagicMock(return_value=results)

        try:
            response = await search.search(
                SearchInput(
                    question="What was Atlas revenue in 2024?",
                    collection_id=cid,
                    user_id=uid,
                    config_metadata={"disable_rerank": True, "cot_enabled": False},
                )
            )
        except HTTPException as error:
            # A future citation validator may explicitly reject invalid evidence.
            response = error
        pipeline.retrieve_documents_by_id.assert_called_once()
        provider.generate_text.assert_called_once()
        prompt = provider.generate_text.call_args.kwargs["prompt"]

    assert kept in prompt
    assert dropped not in prompt
    return response, prompt


class TestGroundedPromptEvidence:
    @pytest.mark.asyncio
    async def test_reported_sources_and_provenance_match_actual_prompt(self, spec_atomicity_db):
        response, prompt = await _search_with_capped_context(
            spec_atomicity_db, "Atlas 2024 revenue was CAD 47.2 million [S1]."
        )
        assert not isinstance(response, HTTPException)
        assert "47.2 million" in response.answer
        assert "[S1]" in response.answer
        assert "INCLUDED_EVIDENCE_ALPHA" in prompt and "OMITTED_EVIDENCE_BETA" not in prompt

        data = response.model_dump()
        if "sources" not in data or "chunk_provenance" not in data:
            # Legacy SearchOutput lacks exact prompt provenance (2c adds sources/chunk_provenance).
            legacy_ids = {
                row.chunk.chunk_id
                for row in (getattr(response, "query_results", None) or [])
                if getattr(row, "chunk", None) is not None
            }
            raise PromptEvidenceMismatchError(
                f"G02: prompt included atlas-a only; response lacks exact prompt provenance "
                f"(query_results={sorted(legacy_ids)})"
            )
        assert {row["chunk_id"] for row in data["sources"]} == {"atlas-a"}
        assert {row["source_id"] for row in data["sources"]} == {"S1"}
        assert data["sources"][0]["cited"] is True
        assert "S1" in prompt
        assert {row["chunk_id"] for row in data["chunk_provenance"]} == {"atlas-a"}

    @pytest.mark.asyncio
    async def test_omitted_chunk_cannot_be_returned_as_citation(self, spec_atomicity_db):
        response, prompt = await _search_with_capped_context(
            spec_atomicity_db, "Atlas 2024 revenue was CAD 47.2 million [S1] [S2]."
        )
        assert "INCLUDED_EVIDENCE_ALPHA" in prompt and "OMITTED_EVIDENCE_BETA" not in prompt
        if isinstance(response, HTTPException):
            assert 400 <= response.status_code < 600
            detail = str(response.detail).lower()
            assert "citation" in detail or "evidence" in detail
            return
        if "[S2]" in response.answer:
            raise UnsupportedCitationError("G02: user-visible answer cites atlas-b, absent from actual provider prompt")
        assert "[S2]" not in response.answer
        assert "[S1]" in response.answer
        sources = response.model_dump()["sources"]
        assert {row["source_id"] for row in sources} == {"S1"}
        assert sources[0]["cited"] is True
