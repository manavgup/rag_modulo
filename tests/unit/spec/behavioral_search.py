"""Offline acceptance harness: actual HTTP, orchestration, stages and persistence.

Only external model/retrieval/provider-configuration services are controlled.
This is not a model-quality benchmark; the fixture records observable calls.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from rag_solution.core.dependencies import (
    get_collection_service,
    get_conversation_service,
    get_current_user,
    get_message_processing_orchestrator,
    get_search_pipeline,
    get_search_service,
)
from rag_solution.file_management.database import get_db
from rag_solution.models import Base, Collection, ConversationMessage, ConversationSession, ConversationSummary, User
from rag_solution.models.file import File
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.user_collection import UserCollection
from rag_solution.repository.collection_repository import CollectionRepository
from rag_solution.repository.conversation_repository import ConversationRepository
from rag_solution.router.conversation_router import router as conversation_router
from rag_solution.router.search_router import router as search_router
from rag_solution.schemas.collection_schema import CollectionStatus
from rag_solution.services.collection_service import CollectionService
from rag_solution.services.conversation_context_service import ConversationContextService
from rag_solution.services.conversation_service import ConversationService
from rag_solution.services.message_processing_orchestrator import MessageProcessingOrchestrator
from rag_solution.services.pipeline_service import PipelineService
from rag_solution.services.prompt_template_service import PromptTemplateService
from rag_solution.services.search_service import SearchService
from vectordbs.data_types import DocumentChunk, DocumentChunkMetadata, DocumentMetadata, QueryResult, Source

FISCAL_2024 = "Atlas FY2024 net income was CAD 10 million."
FISCAL_2025 = "Atlas FY2025 net income was CAD 14 million."
HEADCOUNT = "Atlas headcount was 300 people."
QUESTION_2024 = "What was Atlas FY2024 net income?"
QUESTION_2025 = "What about 2025?"
QUESTION_COMPARE = "How much did it increase?"
QUESTION_SWITCH = "What was Atlas headcount?"


class ContractViolationError(AssertionError):
    """Only an observed product behavior mismatch; never an import or setup error."""


def require_contract(condition: bool, detail: str) -> None:
    if not condition:
        raise ContractViolationError(detail)


def result_for(text: str, chunk_id: str) -> QueryResult:
    doc_id = str(uuid4())
    return QueryResult(
        chunk=DocumentChunk(
            chunk_id=chunk_id,
            text=text,
            document_id=doc_id,
            metadata=DocumentChunkMetadata(source=Source.PDF, page_number=1, chunk_number=0),
        ),
        score=0.95,
        document_id=doc_id,
        chunk_id=chunk_id,
    )


@dataclass
class SearchHarness:
    client: TestClient
    session_id: UUID
    collection_id: UUID
    user_id: UUID
    db: Session
    model: Mock
    rewriter: Mock
    retrieval: Mock
    collection_service: CollectionService
    cot: Mock
    settings: SimpleNamespace
    pipeline: PipelineService
    corpus: list[QueryResult]

    def chat(self, question: str, *, fast: bool = True) -> dict:
        metadata = {"config_metadata": {"cot_enabled": False}} if fast else {}
        response = self.client.post(
            f"/api/conversations/{self.session_id}/messages",
            json={
                "session_id": str(self.session_id),
                "role": "user",
                "message_type": "question",
                "content": question,
                "metadata": metadata,
            },
        )
        assert response.status_code in (200, 201), response.text
        return response.json()

    def search(self, question: str, *, config: dict | None = None, **options):
        return self.client.post(
            "/api/search",
            json={
                "question": question,
                "collection_id": str(self.collection_id),
                "user_id": str(self.user_id),
                "config_metadata": config,
                **options,
            },
        )

    def rows(self) -> list[ConversationMessage]:
        self.db.expire_all()
        return list(self.db.scalars(select(ConversationMessage).order_by(ConversationMessage.created_at)))

    def _all_model_prompts(self) -> list[str]:
        return [call.kwargs["prompt"] for call in self.model.generate_text.call_args_list]

    def rewrite_prompts(self) -> list[str]:
        return [prompt for prompt in self._all_model_prompts() if "Rewritten search query:" in prompt]

    def prompts(self) -> list[str]:
        return [prompt for prompt in self._all_model_prompts() if "Rewritten search query:" not in prompt]

    def revoke_collection_access(self) -> None:
        """Remove the fixture user's collection membership so real ownership checks deny access."""
        self.db.query(UserCollection).filter_by(user_id=self.user_id, collection_id=self.collection_id).delete()
        self.db.commit()


@pytest.fixture
def search_harness() -> Iterator[SearchHarness]:
    engine = create_engine(
        "sqlite+pysqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(
        engine,
        tables=[
            model.__table__
            for model in (
                LLMProvider,
                LLMModel,
                User,
                Collection,
                UserCollection,
                File,
                ConversationSession,
                ConversationMessage,
                ConversationSummary,
            )
        ],
    )
    user_id, collection_id, session_id = uuid4(), uuid4(), uuid4()
    with Session(engine) as db:
        collection = Collection(
            id=collection_id,
            name="Atlas financial documents",
            vector_db_name="atlas_fixture",
            status=CollectionStatus.COMPLETED,
            is_private=True,
        )
        db.add_all(
            [
                User(id=user_id, ibm_id="spec-fixture", email="spec@example.test", name="Spec fixture"),
                collection,
                ConversationSession(
                    id=session_id,
                    user_id=user_id,
                    collection_id=collection_id,
                    session_name="Atlas questions",
                ),
                UserCollection(user_id=user_id, collection_id=collection_id),
            ]
        )
        db.commit()
        settings = SimpleNamespace(
            vector_db="milvus",
            enable_reranking=False,
            number_of_results=40,
            generation_top_k=8,
            rag_debug_write_files=False,
            rag_prompt_template="EVIDENCE:\n{context}\nQUESTION:\n{question}",
            max_context_length=1024,
            search_model_profile="local_fixture",
        )
        templates = PromptTemplateService(db)
        templates.repository = Mock()
        template = SimpleNamespace(id=uuid4(), context_strategy=None, max_context_length=None)
        templates.repository.get_by_id.return_value = template
        provider = Mock()

        def _fixture_generate(*, prompt: str, **_: object) -> str:
            """FollowUpRewrite uses the generation provider; keep answers fixture-stable."""
            if "Follow-up:" in prompt and "Rewritten search query:" in prompt:
                return prompt.rsplit("Follow-up:", 1)[-1].split("Rewritten search query:", 1)[0].strip()
            override = provider.generate_text.return_value
            if isinstance(override, str):
                return override
            return "Grounded fixture answer."

        provider.generate_text = Mock(side_effect=_fixture_generate)
        # Injectable harness hook for tests that still set h.rewriter.*; real rewrite uses provider.
        rewriter = Mock(side_effect=lambda query: query)
        corpus = [
            result_for(FISCAL_2024, "atlas-24"),
            result_for(FISCAL_2025, "atlas-25"),
            result_for(HEADCOUNT, "atlas-people"),
        ]
        retrieval = Mock(return_value=corpus)
        # Real CollectionService access checks against sqlite membership; skip vector-store init.
        collection_service = CollectionService.__new__(CollectionService)
        collection_service.db = db
        collection_service.settings = settings
        collection_service.collection_repository = CollectionRepository(db)
        with patch("rag_solution.services.pipeline_service.VectorStoreFactory") as vector_factory:
            pipeline = PipelineService(db, settings, prompt_template_service=templates)
            vector_factory.return_value.get_datastore.assert_called_once_with("milvus")
        pipeline_id = uuid4()
        pipeline.get_default_pipeline = Mock(return_value=SimpleNamespace(id=pipeline_id))
        pipeline._validate_configuration = Mock(return_value=(None, {}, provider))
        pipeline._get_templates = Mock(return_value=(template, None))
        # Keep production QueryRewriter (SimpleQueryRewriter) so FollowUpRewrite uses provider.
        pipeline.retrieve_documents_by_id = retrieval
        pipeline.generate_document_metadata = Mock(
            side_effect=lambda results, _collection: [
                DocumentMetadata(document_name=entry.chunk.chunk_id) for entry in results
            ]
        )

        llm_provider_service = Mock()
        llm_provider_service.get_user_provider.return_value = None
        search_service = SearchService(db, settings, pipeline_service=pipeline)
        search_service._collection_service = collection_service
        # Old legacy CoT is not exercised by ordinary fast fixture requests.
        # When explicitly tested, fail unexpectedly if the legacy side path runs.
        cot = Mock()
        cot.execute_chain_of_thought = AsyncMock()
        search_service._chain_of_thought_service = cot

        repo = ConversationRepository(db)
        entity_service = Mock()
        entity_service.extract_entities = AsyncMock(return_value=[])
        context = ConversationContextService(db, settings, entity_service)
        token_tracking = Mock()
        token_tracking.check_usage_warning = AsyncMock(return_value=None)
        orchestrator = MessageProcessingOrchestrator(
            db, settings, repo, search_service, context, token_tracking, llm_provider_service
        )
        conversation = ConversationService(db, settings, repo, Mock())
        app = FastAPI()
        app.include_router(conversation_router)
        app.include_router(search_router)

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = lambda: {"uuid": str(user_id)}
        app.dependency_overrides[get_collection_service] = lambda: collection_service
        app.dependency_overrides[get_conversation_service] = lambda: conversation
        app.dependency_overrides[get_message_processing_orchestrator] = lambda: orchestrator
        app.dependency_overrides[get_search_service] = lambda: search_service
        from rag_solution.search.pipeline import SearchPipeline

        app.dependency_overrides[get_search_pipeline] = lambda: SearchPipeline(settings, pipeline, search_service)
        with TestClient(app) as client:
            yield SearchHarness(
                client,
                session_id,
                collection_id,
                user_id,
                db,
                provider,
                rewriter,
                retrieval,
                collection_service,
                cot,
                settings,
                pipeline,
                corpus,
            )
    engine.dispose()
