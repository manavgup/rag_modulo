"""Acceptance: request SQL budget in docs/specs/request-query-target.md.

Real Postgres. Production JWT (SKIP_AUTH off). SQLAlchemy counts statements.
Budget tests are strict xfail until the follow-up implementation PRs land.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from rag_solution.models.collection import Collection
from rag_solution.models.conversation import ConversationMessage, ConversationSession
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

SEARCH_SQL_BUDGET = 2
SEARCH_COLD_SQL_BUDGET = 3
CHAT_SQL_BUDGET = 4
DENIED_SQL_BUDGET = 2
ANSWER = "Atlas FY2024 net income was CAD 10 million."
DOC_ID = "atlas-doc-1"
SPEC = "docs/specs/request-query-target.md"
UPDATED_TEMPLATE_MARK = "CACHE_INVALIDATION_MARK_V2"

BUDGET_XFAIL = pytest.mark.xfail(
    strict=True,
    reason=f"Budget not implemented yet; see {SPEC}",
)


def _postgres_url() -> str:
    user = os.getenv("COLLECTIONDB_USER", "rag_modulo_user")
    password = os.getenv("COLLECTIONDB_PASS", "rag_modulo_password")
    host = os.getenv("COLLECTIONDB_HOST", "127.0.0.1")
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
        pytest.skip(f"Postgres required for request query-budget acceptance: {exc}")


class QueryCounter:
    def __init__(self) -> None:
        self.statements: list[str] = []
        self.enabled = False

    def on_execute(self, conn, cursor, statement, parameters, context, executemany) -> None:
        if self.enabled:
            self.statements.append(" ".join(str(statement).split()))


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


def _seed(db: Session) -> dict:
    user_id = uuid4()
    other_id = uuid4()
    provider_id = uuid4()
    collection_id = uuid4()
    session_id = uuid4()
    rag_template_id = uuid4()
    file_path = Path("/tmp/request-query-target-atlas.txt")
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
                ibm_id="budget-ibm-id",
                email="budget@example.com",
                name="Budget User",
                role="admin",
                preferred_provider_id=provider_id,
            ),
            User(
                id=other_id,
                ibm_id="other-ibm-id",
                email="other@example.com",
                name="Other User",
                role="user",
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
            retriever="vector",
            context_strategy="priority",
            config_metadata=None,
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
                id=rag_template_id,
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
    return {
        "user_id": user_id,
        "other_id": other_id,
        "collection_id": collection_id,
        "session_id": session_id,
        "rag_template_id": rag_template_id,
    }


def _jwt_headers(user_id, email: str, name: str, role: str) -> dict[str, str]:
    from core.config import get_settings

    settings = get_settings()
    token = jwt.encode(
        {"sub": str(user_id), "email": email, "name": name, "uuid": str(user_id), "role": role},
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    if isinstance(token, bytes):
        token = token.decode("utf-8")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def budget_app(postgres_available, monkeypatch) -> Iterator[tuple[TestClient, dict, Session, dict]]:
    monkeypatch.setenv("SKIP_AUTH", "false")
    monkeypatch.setenv("DEVELOPMENT_MODE", "false")
    monkeypatch.setenv("TESTING", "false")
    monkeypatch.setenv("SEARCH_MODEL_PROFILE", "local_fixture")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-budget")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "openai")
    monkeypatch.setenv("ENABLE_RERANKING", "false")
    monkeypatch.setenv("COLLECTIONDB_HOST", os.getenv("COLLECTIONDB_HOST", "127.0.0.1"))
    if os.environ["COLLECTIONDB_HOST"] == "localhost":
        monkeypatch.setenv("COLLECTIONDB_HOST", "127.0.0.1")
    monkeypatch.setenv("COLLECTIONDB_NAME", "rag_modulo")
    monkeypatch.setenv("JWT_SECRET_KEY", "measure-jwt-secret-key-for-query-budget")
    from core.config import get_settings

    get_settings.cache_clear()

    from rag_solution.file_management.database import Base, SessionLocal, engine

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    ids = _seed(db)
    captured: dict = {"prompts": [], "retrieve_calls": 0}

    def fake_retrieve(self, query, collection_name, number_of_results=5):
        captured["retrieve_calls"] += 1
        from core.config import get_settings as _settings
        from vectordbs.utils.embeddings import get_embeddings_for_vector_store

        get_embeddings_for_vector_store(query, settings=_settings())
        return _canned_results()

    def fake_generate_text(self, *args, **kwargs):
        prompt = kwargs.get("prompt") or (args[1] if len(args) > 1 else "")
        captured["prompts"].append(prompt)
        if isinstance(prompt, str) and "Follow-up:" in prompt and "Rewritten search query:" in prompt:
            return prompt.rsplit("Follow-up:", 1)[-1].split("Rewritten search query:", 1)[0].strip()
        return ANSWER

    patches = [
        patch("vectordbs.milvus_store.MilvusStore._connect", lambda self, attempts=3: None),
        patch("vectordbs.milvus_store.MilvusStore.retrieve_documents", fake_retrieve),
        patch(
            "rag_solution.services.collection_service.CollectionService._get_batch_document_chunk_counts",
            lambda self, collection_name, document_ids: dict.fromkeys(document_ids, 1),
        ),
        patch("rag_solution.generation.providers.openai.OpenAILLM.generate_text", fake_generate_text),
        patch(
            "rag_solution.generation.providers.openai.OpenAILLM.get_embeddings",
            lambda self, texts: [[0.1, 0.2, 0.3]] if isinstance(texts, str) else [[0.1, 0.2, 0.3] for _ in texts],
        ),
        patch("rag_solution.generation.providers.openai.OpenAILLM.validate_client", lambda self: None),
    ]
    for item in patches:
        item.start()
    from main import app

    owner = _jwt_headers(ids["user_id"], "budget@example.com", "Budget User", "admin")
    other = _jwt_headers(ids["other_id"], "other@example.com", "Other User", "user")
    ids["owner_headers"] = owner
    ids["other_headers"] = other
    try:
        with TestClient(app) as client:
            yield client, ids, db, captured
    finally:
        for item in patches:
            item.stop()
        db.close()
        get_settings.cache_clear()


def _search(client: TestClient, ids: dict, headers: dict | None = None):
    return client.post(
        "/api/search",
        json={
            "question": "What was Atlas FY2024 net income?",
            "collection_id": str(ids["collection_id"]),
            "user_id": str(ids["user_id"]),
        },
        headers=headers or ids["owner_headers"],
    )


def _chat(client: TestClient, ids: dict, content: str, headers: dict | None = None):
    return client.post(
        f"/api/conversations/{ids['session_id']}/messages",
        json={
            "session_id": str(ids["session_id"]),
            "role": "user",
            "message_type": "question",
            "content": content,
        },
        headers=headers or ids["owner_headers"],
    )


def _count(counter: QueryCounter) -> None:
    counter.statements.clear()
    counter.enabled = True


def _stop(counter: QueryCounter) -> list[str]:
    counter.enabled = False
    print(f"counted_sql={len(counter.statements)}")
    for index, statement in enumerate(counter.statements, 1):
        print(f"  {index:02d}. {statement[:220]}")
    return list(counter.statements)


def test_jwt_search_returns_answer(budget_app) -> None:
    client, ids, _db, captured = budget_app
    response = _search(client, ids)
    assert response.status_code == 200, response.text
    assert response.json()["answer"] == ANSWER
    assert captured["retrieve_calls"] == 1


def test_search_denies_non_member_with_same_budget(budget_app, query_counter) -> None:
    client, ids, _db, captured = budget_app
    _count(query_counter)
    response = _search(client, ids, headers=ids["other_headers"])
    statements = _stop(query_counter)
    assert response.status_code in (403, 404), response.text
    assert captured["retrieve_calls"] == 0
    assert len(statements) <= DENIED_SQL_BUDGET, statements


def test_chat_denies_non_owner(budget_app, query_counter) -> None:
    client, ids, db, captured = budget_app
    before = db.query(ConversationMessage).count()
    _count(query_counter)
    response = _chat(client, ids, "What was Atlas FY2024 net income?", headers=ids["other_headers"])
    statements = _stop(query_counter)
    assert response.status_code in (403, 404), response.text
    assert captured["retrieve_calls"] == 0
    assert db.query(ConversationMessage).count() == before
    assert len(statements) <= DENIED_SQL_BUDGET, statements


def test_settings_update_is_used_on_next_search(budget_app) -> None:
    client, ids, db, captured = budget_app
    first = _search(client, ids)
    assert first.status_code == 200, first.text
    template = db.query(PromptTemplate).filter(PromptTemplate.id == ids["rag_template_id"]).one()
    update = client.put(
        f"/api/users/{ids['user_id']}/prompt-templates/{ids['rag_template_id']}",
        json={
            "name": template.name,
            "user_id": str(ids["user_id"]),
            "template_type": "RAG_QUERY",
            "template_format": f"{UPDATED_TEMPLATE_MARK}\nEVIDENCE:\n{{context}}\nQUESTION:\n{{question}}",
            "input_variables": {"context": "str", "question": "str"},
            "is_default": True,
        },
        headers=ids["owner_headers"],
    )
    assert update.status_code == 200, update.text
    captured["prompts"].clear()
    second = _search(client, ids)
    assert second.status_code == 200, second.text
    joined = "\n".join(str(prompt) for prompt in captured["prompts"])
    assert UPDATED_TEMPLATE_MARK in joined, captured["prompts"]


@BUDGET_XFAIL
def test_search_warm_query_budget(budget_app, query_counter) -> None:
    client, ids, _db, _captured = budget_app
    warmup = _search(client, ids)
    assert warmup.status_code == 200, warmup.text
    _count(query_counter)
    response = _search(client, ids)
    statements = _stop(query_counter)
    assert response.status_code == 200, response.text
    assert response.json()["answer"] == ANSWER
    assert len(statements) <= SEARCH_SQL_BUDGET, f"counted {len(statements)} SQL: {statements}"


@BUDGET_XFAIL
def test_search_cold_cache_query_budget(budget_app, query_counter) -> None:
    client, ids, _db, _captured = budget_app
    _count(query_counter)
    response = _search(client, ids)
    statements = _stop(query_counter)
    assert response.status_code == 200, response.text
    assert len(statements) <= SEARCH_COLD_SQL_BUDGET, f"counted {len(statements)} SQL: {statements}"


@BUDGET_XFAIL
def test_chat_warm_query_budget(budget_app, query_counter) -> None:
    client, ids, db, _captured = budget_app
    first = _chat(client, ids, "What was Atlas FY2024 net income?")
    assert first.status_code == 201, first.text
    warmup = _search(client, ids)
    assert warmup.status_code == 200, warmup.text
    before = db.query(ConversationMessage).count()
    _count(query_counter)
    response = _chat(client, ids, "And the year before?")
    statements = _stop(query_counter)
    assert response.status_code == 201, response.text
    assert response.json()["content"] == ANSWER
    assert db.query(ConversationMessage).count() == before + 2
    assert len(statements) <= CHAT_SQL_BUDGET, f"counted {len(statements)} SQL: {statements}"
