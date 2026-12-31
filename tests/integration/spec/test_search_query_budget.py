"""Acceptance: search/chat config query budget against real Postgres."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from rag_solution.models.collection import Collection
from rag_solution.models.conversation import ConversationSession
from rag_solution.models.file import File
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_parameters import LLMParameters
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.pipeline import PipelineConfig
from rag_solution.models.prompt_template import PromptTemplate
from rag_solution.models.user import User
from rag_solution.models.user_collection import UserCollection
from rag_solution.schemas.collection_schema import CollectionStatus
from rag_solution.schemas.llm_model_schema import ModelType
from rag_solution.schemas.prompt_template_schema import PromptTemplateType
from vectordbs.data_types import DocumentChunk, DocumentChunkMetadata, QueryResult, Source

pytestmark = pytest.mark.integration

SEARCH_SQL_BUDGET = 12
CHAT_SQL_BUDGET = 20
FOLLOWUP_SQL_BUDGET = 19
ANSWER = "Atlas FY2024 net income was CAD 10 million."
DOC_ID = "atlas-doc-1"


def _postgres_url() -> str:
    user = os.getenv("COLLECTIONDB_USER", "rag_modulo_user")
    password = os.getenv("COLLECTIONDB_PASS", "rag_modulo_password")
    host = os.getenv("COLLECTIONDB_HOST", "localhost")
    port = os.getenv("COLLECTIONDB_PORT", "5432")
    name = os.getenv("COLLECTIONDB_NAME", "rag_modulo")
    return f"postgresql://{user}:{password}@{host}:{port}/{name}"


@pytest.fixture(scope="module")
def postgres_available() -> None:
    from sqlalchemy import create_engine, text

    try:
        engine = create_engine(_postgres_url())
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine.dispose()
    except Exception as exc:  # pragma: no cover - environment gate
        pytest.skip(f"Postgres required for query-budget acceptance: {exc}")


class QueryCounter:
    def __init__(self) -> None:
        self.statements: list[str] = []
        self.engine_ids: set[int] = set()
        self.enabled = False

    def on_execute(self, conn, cursor, statement, parameters, context, executemany) -> None:
        if not self.enabled:
            return
        self.statements.append(" ".join(str(statement).split()))
        self.engine_ids.add(id(conn.engine))


@pytest.fixture
def query_counter() -> Iterator[QueryCounter]:
    counter = QueryCounter()
    event.listen(Engine, "before_cursor_execute", counter.on_execute)
    try:
        yield counter
    finally:
        event.remove(Engine, "before_cursor_execute", counter.on_execute)


def _canned_results() -> list[QueryResult]:
    return [
        QueryResult(
            chunk=DocumentChunk(
                chunk_id="atlas-24",
                text=ANSWER,
                document_id=DOC_ID,
                metadata=DocumentChunkMetadata(source=Source.PDF, page_number=1, chunk_number=0),
            ),
            score=0.95,
            document_id=DOC_ID,
            chunk_id="atlas-24",
        )
    ]


def _seed(db: Session, *, retriever: str, config_metadata: dict | None) -> dict:
    user_id = uuid4()
    provider_id = uuid4()
    collection_id = uuid4()
    session_id = uuid4()
    file_path = Path("/tmp/query-budget-atlas.txt")
    file_path.write_text(ANSWER, encoding="utf-8")
    db.add(
        LLMProvider(
            id=provider_id,
            name="openai",
            base_url="https://api.openai.com/v1",
            api_key="sk-budget",
            is_active=True,
            is_default=True,
        )
    )
    db.flush()
    db.add_all(
        [
            LLMModel(
                provider_id=provider_id,
                model_id="gpt-4o-mini",
                default_model_id="gpt-4o-mini",
                model_type=ModelType.GENERATION,
                is_default=True,
                is_active=True,
            ),
            LLMModel(
                provider_id=provider_id,
                model_id="text-embedding-3-small",
                default_model_id="text-embedding-3-small",
                model_type=ModelType.EMBEDDING,
                is_default=True,
                is_active=True,
            ),
            User(
                id=user_id,
                ibm_id="measure-ibm-id",
                email="measure@example.com",
                name="Measure User",
                role="admin",
                preferred_provider_id=provider_id,
            ),
        ]
    )
    db.flush()
    db.add(
        Collection(
            id=collection_id,
            name="Atlas",
            vector_db_name="atlas_budget",
            status=CollectionStatus.COMPLETED,
            is_private=True,
        )
    )
    db.flush()
    db.add(UserCollection(user_id=user_id, collection_id=collection_id))
    db.add(
        File(
            user_id=user_id,
            collection_id=collection_id,
            filename="atlas.txt",
            file_path=str(file_path),
            file_type="txt",
            document_id=DOC_ID,
            file_metadata={"total_pages": 1, "total_chunks": 1},
        )
    )
    db.add(
        PipelineConfig(
            user_id=user_id,
            name="Default Pipeline",
            description="budget",
            chunking_strategy="fixed",
            embedding_model="text-embedding-3-small",
            retriever=retriever,
            context_strategy="priority",
            config_metadata=config_metadata,
            is_default=True,
            provider_id=provider_id,
        )
    )
    db.add(
        LLMParameters(
            user_id=user_id,
            name="default",
            max_new_tokens=256,
            temperature=0.2,
            top_k=40,
            top_p=1.0,
            is_default=True,
        )
    )
    db.add_all(
        [
            PromptTemplate(
                user_id=user_id,
                name="RAG Query",
                template_type=PromptTemplateType.RAG_QUERY,
                template_format="EVIDENCE:\n{context}\nQUESTION:\n{question}",
                input_variables={"context": "str", "question": "str"},
                is_default=True,
            ),
            PromptTemplate(
                user_id=user_id,
                name="Question Generation",
                template_type=PromptTemplateType.QUESTION_GENERATION,
                template_format="Generate questions from {context}",
                input_variables={"context": "str"},
                is_default=True,
            ),
            PromptTemplate(
                user_id=user_id,
                name="Podcast Generation",
                template_type=PromptTemplateType.PODCAST_GENERATION,
                template_format="Podcast from {context}",
                input_variables={"context": "str"},
                is_default=True,
            ),
        ]
    )
    db.add(
        ConversationSession(
            id=session_id,
            user_id=user_id,
            collection_id=collection_id,
            session_name="Budget session",
        )
    )
    db.commit()
    return {"user_id": user_id, "collection_id": collection_id, "session_id": session_id}


@pytest.fixture
def budget_app(postgres_available, monkeypatch) -> Iterator[tuple[TestClient, dict, Session]]:
    os.environ["SKIP_AUTH"] = "true"
    os.environ["DEVELOPMENT_MODE"] = "true"
    os.environ["SEARCH_MODEL_PROFILE"] = "local_fixture"
    os.environ["LLM_PROVIDER"] = "openai"
    os.environ["OPENAI_API_KEY"] = "sk-budget"
    os.environ["EMBEDDING_PROVIDER"] = "openai"
    from core.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("ENABLE_RERANKING", "false")
    monkeypatch.setenv("MOCK_USER_EMAIL", "measure@example.com")
    monkeypatch.setenv("MOCK_USER_IBM_ID", "measure-ibm-id")
    monkeypatch.setenv("COLLECTIONDB_HOST", os.getenv("COLLECTIONDB_HOST", "localhost"))

    from rag_solution.file_management.database import Base, SessionLocal, engine

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    ids = _seed(db, retriever="vector", config_metadata=None)

    def fake_retrieve(self, query, collection_name, number_of_results=5):
        from core.config import get_settings
        from vectordbs.utils.embeddings import get_embeddings_for_vector_store

        get_embeddings_for_vector_store(query, settings=get_settings())
        return _canned_results()

    def fake_generate_text(self, *args, **kwargs):
        prompt = kwargs.get("prompt") or ""
        if "Follow-up:" in prompt and "Rewritten search query:" in prompt:
            return prompt.rsplit("Follow-up:", 1)[-1].split("Rewritten search query:", 1)[0].strip()
        return ANSWER

    def fake_connect(self, attempts=3):
        return None

    def fake_chunk_counts(self, collection_name, document_ids):
        return dict.fromkeys(document_ids, 1)

    def fake_embeddings(self, texts):
        if isinstance(texts, str):
            return [[0.1, 0.2, 0.3]]
        return [[0.1, 0.2, 0.3] for _ in texts]

    def fake_validate_client(self):
        return None

    patches = [
        patch("vectordbs.milvus_store.MilvusStore._connect", fake_connect),
        patch("vectordbs.milvus_store.MilvusStore.retrieve_documents", fake_retrieve),
        patch(
            "rag_solution.services.collection_service.CollectionService._get_batch_document_chunk_counts",
            fake_chunk_counts,
        ),
        patch("rag_solution.generation.providers.openai.OpenAILLM.generate_text", fake_generate_text),
        patch("rag_solution.generation.providers.openai.OpenAILLM.get_embeddings", fake_embeddings),
        patch("rag_solution.generation.providers.openai.OpenAILLM.validate_client", fake_validate_client),
    ]
    for item in patches:
        item.start()
    from main import app

    try:
        with TestClient(app) as client:
            yield client, ids, db
    finally:
        for item in patches:
            item.stop()
        db.close()


def _search(client: TestClient, ids: dict) -> dict:
    response = client.post(
        "/api/search",
        json={
            "question": "What was Atlas FY2024 net income?",
            "collection_id": str(ids["collection_id"]),
            "user_id": str(ids["user_id"]),
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_search_query_budget_and_answer(budget_app, query_counter) -> None:
    client, ids, _db = budget_app
    warmup = _search(client, ids)
    assert warmup["answer"] == ANSWER
    query_counter.statements.clear()
    query_counter.engine_ids.clear()
    query_counter.enabled = True
    body = _search(client, ids)
    query_counter.enabled = False
    assert body["answer"] == ANSWER
    assert body["sources"]
    assert len(query_counter.statements) <= SEARCH_SQL_BUDGET, query_counter.statements
    assert len(query_counter.engine_ids) == 1, query_counter.engine_ids


def test_hybrid_null_metadata_does_not_insert_pipeline(budget_app, query_counter) -> None:
    client, ids, db = budget_app
    pipeline = db.query(PipelineConfig).filter(PipelineConfig.user_id == ids["user_id"]).one()
    pipeline.retriever = "hybrid"
    pipeline.config_metadata = None
    db.commit()
    before = db.query(PipelineConfig).filter(PipelineConfig.user_id == ids["user_id"]).count()
    body = _search(client, ids)
    after = db.query(PipelineConfig).filter(PipelineConfig.user_id == ids["user_id"]).count()
    assert body["answer"] == ANSWER
    assert after == before


def test_search_denies_user_without_membership(budget_app) -> None:
    client, ids, db = budget_app
    db.query(UserCollection).filter_by(user_id=ids["user_id"], collection_id=ids["collection_id"]).delete()
    db.commit()
    response = client.post(
        "/api/search",
        json={
            "question": "What was Atlas FY2024 net income?",
            "collection_id": str(ids["collection_id"]),
            "user_id": str(ids["user_id"]),
        },
    )
    assert response.status_code == 403


def test_chat_query_budget_and_answer(budget_app, query_counter) -> None:
    client, ids, _db = budget_app
    payload = {
        "session_id": str(ids["session_id"]),
        "role": "user",
        "message_type": "question",
        "content": "What was Atlas FY2024 net income?",
    }
    first = client.post(f"/api/conversations/{ids['session_id']}/messages", json=payload)
    assert first.status_code == 201, first.text
    assert first.json()["content"] == ANSWER
    query_counter.statements.clear()
    query_counter.engine_ids.clear()
    query_counter.enabled = True
    second = client.post(
        f"/api/conversations/{ids['session_id']}/messages",
        json={**payload, "content": "And the year before?"},
    )
    query_counter.enabled = False
    assert second.status_code == 201, second.text
    assert second.json()["content"] == ANSWER
    assert len(query_counter.statements) <= FOLLOWUP_SQL_BUDGET, query_counter.statements
    assert len(query_counter.engine_ids) == 1
