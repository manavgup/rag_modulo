"""Conversation routes create, list, and protect owned sessions."""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from rag_solution.core.dependencies import get_current_user, get_db, get_search_pipeline
from rag_solution.search.response_schema import SearchResponse
from rag_solution.models.collection import Collection
from rag_solution.models.conversation import ConversationMessage, ConversationSession, ConversationSummary
from rag_solution.models.file import File
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.question import SuggestedQuestion
from rag_solution.models.user import User
from rag_solution.models.user_collection import UserCollection
from rag_solution.router.conversation_router import router

pytestmark = pytest.mark.unit

POSTGRES_URL = os.environ.get(
    "RAG_TEST_POSTGRES_URL",
    "postgresql://raguser:ragpass@localhost:5432/rag_round2",
)


def _postgres_available() -> bool:
    try:
        engine = create_engine(POSTGRES_URL)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        engine.dispose()
        return True
    except Exception:
        return False


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, object, object, object]]:
    monkeypatch.setattr(
        "vectordbs.factory.VectorStoreFactory.get_datastore",
        lambda _self, _name: object(),
    )
    use_postgres = _postgres_available()
    if use_postgres:
        engine = create_engine(POSTGRES_URL)
    else:
        engine = create_engine(
            "sqlite+pysqlite://",
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
        engine.dialect.type_compiler_instance.visit_UUID = lambda _type, **_kw: "CHAR(32)"
        engine.dialect.type_compiler_instance.visit_JSONB = lambda _type, **_kw: "JSON"

        @event.listens_for(engine, "connect")
        def _fk(dbapi_connection, _record):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")

    tables = [
        LLMProvider.__table__,
        LLMModel.__table__,
        User.__table__,
        Collection.__table__,
        UserCollection.__table__,
        File.__table__,
        ConversationSession.__table__,
        ConversationMessage.__table__,
        ConversationSummary.__table__,
        SuggestedQuestion.__table__,
    ]
    for table in reversed(tables):
        table.drop(engine, checkfirst=True)
    for table in tables:
        table.create(engine, checkfirst=True)
    factory = sessionmaker(bind=engine)
    db = factory()
    owner = User(ibm_id=f"owner-{uuid4()}", email=f"{uuid4()}@example.com", name="Owner")
    stranger = User(ibm_id=f"stranger-{uuid4()}", email=f"{uuid4()}@example.com", name="Stranger")
    collection = Collection(name=f"chat-{uuid4()}", vector_db_name=f"vec_{uuid4().hex}", status="completed")
    db.add_all([owner, stranger, collection])
    db.commit()
    owner_id = owner.id
    stranger_id = stranger.id
    collection_id = collection.id
    db.add(UserCollection(user_id=owner_id, collection_id=collection_id))
    db.commit()
    db.close()

    app = FastAPI()
    app.include_router(router)

    def override_db() -> Iterator[Session]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    current = {"uuid": str(owner_id), "user_id": owner_id}

    def override_user() -> dict:
        return current

    class FakePipeline:
        settings = type("Settings", (), {})()

        async def run(self, _request, _cfg):
            return SearchResponse(answer="Quarterly revenue was 42 million.")

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[get_search_pipeline] = lambda: FakePipeline()
    with TestClient(app) as client:
        client.current = current  # type: ignore[attr-defined]
        yield client, owner_id, stranger_id, collection_id

    for table in reversed(tables):
        table.drop(engine, checkfirst=True)
    engine.dispose()


def test_owner_can_create_list_update_and_delete_conversation(
    api: tuple[TestClient, object, object, object],
) -> None:
    client, owner_id, stranger_id, collection_id = api
    created = client.post(
        "/api/conversations",
        json={"collection_id": str(collection_id), "session_name": "Revenue chat"},
    )
    assert created.status_code == 201, created.text
    session_id = created.json()["id"]
    listed = client.get("/api/conversations")
    assert listed.status_code == 200, listed.text
    assert any(item["id"] == session_id for item in listed.json())
    fetched = client.get(f"/api/conversations/{session_id}")
    assert fetched.status_code == 200, fetched.text
    updated = client.put(f"/api/conversations/{session_id}", json={"session_name": "Renamed chat"})
    assert updated.status_code == 200, updated.text
    messages = client.get(f"/api/conversations/{session_id}/messages")
    assert messages.status_code == 200, messages.text
    stats = client.get(f"/api/conversations/{session_id}/statistics")
    assert stats.status_code == 200, stats.text
    archived = client.post(f"/api/conversations/{session_id}/archive")
    assert archived.status_code == 200, archived.text
    restored = client.post(f"/api/conversations/{session_id}/restore")
    assert restored.status_code == 200, restored.text
    exported = client.post(f"/api/conversations/{session_id}/export")
    assert exported.status_code == 200, exported.text
    summary = client.get(f"/api/conversations/{session_id}/summary")
    assert summary.status_code == 200, summary.text
    suggestions = client.get(f"/api/conversations/{session_id}/suggestions")
    assert suggestions.status_code == 200, suggestions.text
    named = client.post(f"/api/conversations/{session_id}/generate-name")
    assert named.status_code == 200, named.text
    renamed = client.post("/api/conversations/bulk-rename")
    assert renamed.status_code == 200, renamed.text
    quiet = TestClient(client.app, raise_server_exceptions=False)
    posted = quiet.post(
        f"/api/conversations/{session_id}/messages",
        json={
            "session_id": session_id,
            "content": "What was quarterly revenue?",
            "role": "user",
            "message_type": "question",
        },
    )
    assert posted.status_code == 201, posted.text
    assert posted.json()["content"] == "Quarterly revenue was 42 million."
    deep = quiet.post(
        f"/api/conversations/{session_id}/messages",
        json={
            "session_id": session_id,
            "content": "What was quarterly revenue?",
            "role": "user",
            "message_type": "question",
            "generation_mode": "deep",
            "metadata": {"config_metadata": {"generation_mode": "deep"}},
        },
    )
    assert deep.status_code in {400, 422}, deep.text
    suggested = client.post(
        f"/api/conversations/{session_id}/conversation-suggestions",
        json={
            "session_id": session_id,
            "collection_id": str(collection_id),
            "last_message": "What was quarterly revenue?",
            "max_suggestions": 3,
        },
    )
    assert suggested.status_code == 200, suggested.text

    client.current["uuid"] = str(stranger_id)  # type: ignore[attr-defined]
    client.current["user_id"] = stranger_id  # type: ignore[attr-defined]
    stranger = client.get(f"/api/conversations/{session_id}")
    assert stranger.status_code == 404
    assert client.put(f"/api/conversations/{session_id}", json={"session_name": "stolen"}).status_code == 404
    assert client.delete(f"/api/conversations/{session_id}").status_code == 404
    assert client.get(f"/api/conversations/{session_id}/messages").status_code == 404
    assert client.post(f"/api/conversations/{session_id}/archive").status_code == 404
    assert client.post(f"/api/conversations/{session_id}/restore").status_code == 404
    assert client.post(f"/api/conversations/{session_id}/export").status_code == 404
    assert client.get(f"/api/conversations/{session_id}/statistics").status_code == 404

    client.current["uuid"] = str(owner_id)  # type: ignore[attr-defined]
    client.current["user_id"] = owner_id  # type: ignore[attr-defined]
    deleted = client.delete(f"/api/conversations/{session_id}")
    assert deleted.status_code == 204, deleted.text
    missing = client.get(f"/api/conversations/{session_id}")
    assert missing.status_code == 404


def test_conversation_routes_reject_invalid_and_missing_records(
    api: tuple[TestClient, object, object, object],
) -> None:
    client, _owner_id, _stranger_id, collection_id = api
    invalid = client.post("/api/conversations", json={"collection_id": str(collection_id), "session_name": ""})
    assert invalid.status_code == 422
    missing = client.get(f"/api/conversations/{uuid4()}")
    assert missing.status_code == 404
    bad_id = client.get("/api/conversations/not-a-uuid")
    assert bad_id.status_code == 422
    missing = uuid4()
    assert client.put(f"/api/conversations/{missing}", json={"session_name": "gone"}).status_code == 404
    assert client.delete(f"/api/conversations/{missing}").status_code == 404
    assert client.get(f"/api/conversations/{missing}/messages").status_code == 404
    assert client.get(f"/api/conversations/{missing}/statistics").status_code == 404
    assert client.post(f"/api/conversations/{missing}/archive").status_code == 404
    assert client.post(f"/api/conversations/{missing}/export").status_code == 404
    assert client.get(f"/api/conversations/{missing}/summary").status_code == 404
    filtered = client.get("/api/conversations", params={"collection_id": str(collection_id)})
    assert filtered.status_code == 200
