"""HTTP conversation CRUD and ownership against a real SQLite database."""

from __future__ import annotations

from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from rag_solution.file_management.database import get_db
from rag_solution.models.collection import Collection
from rag_solution.models.conversation import ConversationMessage, ConversationSession, ConversationSummary
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.user import User
from rag_solution.router.conversation_router import router
from rag_solution.schemas.collection_schema import CollectionStatus
from rag_solution.schemas.conversation_schema import MessageRole, MessageType

pytestmark = pytest.mark.unit


@pytest.fixture
def api() -> Iterator[tuple[TestClient, Session, User, User, Collection]]:
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    engine.dialect.type_compiler_instance.visit_UUID = lambda _type, **_kw: "CHAR(32)"
    for table in (
        LLMProvider.__table__,
        LLMModel.__table__,
        User.__table__,
        Collection.__table__,
        ConversationSession.__table__,
        ConversationMessage.__table__,
        ConversationSummary.__table__,
    ):
        table.create(engine, checkfirst=True)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    db = session_factory()
    owner = User(id=uuid4(), ibm_id="owner", email="owner@example.com", name="Owner")
    stranger = User(id=uuid4(), ibm_id="stranger", email="stranger@example.com", name="Stranger")
    collection = Collection(
        id=uuid4(),
        name="Router Collection",
        vector_db_name="router_coll",
        status=CollectionStatus.COMPLETED,
        is_private=True,
    )
    db.add_all([owner, stranger, collection])
    db.commit()

    app = FastAPI()

    @app.middleware("http")
    async def inject_user(request: Request, call_next):
        user_uuid = request.headers.get("X-Test-User-Id")
        request.state.user = {"uuid": user_uuid} if user_uuid else {}
        return await call_next(request)

    app.include_router(router)

    def override_db() -> Iterator[Session]:
        yield db

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        yield client, db, owner, stranger, collection
    db.close()
    engine.dispose()


def test_conversation_crud_and_owner_isolation(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, db, owner, stranger, collection = api
    headers = {"X-Test-User-Id": str(owner.id)}
    created = client.post(
        "/api/conversations",
        headers=headers,
        json={"collection_id": str(collection.id), "session_name": "Owner session"},
    )
    assert created.status_code == 201
    session_id = created.json()["id"]
    assert created.json()["user_id"] == str(owner.id)

    listed = client.get("/api/conversations", headers=headers)
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [session_id]

    fetched = client.get(f"/api/conversations/{session_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["session_name"] == "Owner session"

    updated = client.put(
        f"/api/conversations/{session_id}",
        headers=headers,
        json={"session_name": "Renamed session"},
    )
    assert updated.status_code == 200
    assert updated.json()["session_name"] == "Renamed session"

    stranger_headers = {"X-Test-User-Id": str(stranger.id)}
    hidden = client.get(f"/api/conversations/{session_id}", headers=stranger_headers)
    assert hidden.status_code == 404
    hidden_update = client.put(
        f"/api/conversations/{session_id}",
        headers=stranger_headers,
        json={"session_name": "Hijack"},
    )
    assert hidden_update.status_code == 404
    hidden_delete = client.delete(f"/api/conversations/{session_id}", headers=stranger_headers)
    assert hidden_delete.status_code == 404
    stored = db.get(ConversationSession, UUID(created.json()["id"]))
    assert stored is not None
    assert stored.session_name == "Renamed session"

    deleted = client.delete(f"/api/conversations/{session_id}", headers=headers)
    assert deleted.status_code == 204
    gone = client.get(f"/api/conversations/{session_id}", headers=headers)
    assert gone.status_code == 404


def test_conversation_messages_are_owner_only(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, db, owner, stranger, collection = api
    headers = {"X-Test-User-Id": str(owner.id)}
    created = client.post(
        "/api/conversations",
        headers=headers,
        json={"collection_id": str(collection.id), "session_name": "Messages"},
    )
    session_id = created.json()["id"]
    from rag_solution.models.conversation import ConversationMessage as MessageRow

    db.add(
        MessageRow(
            session_id=UUID(created.json()["id"]),
            content="Stored question",
            role=MessageRole.USER.value,
            message_type=MessageType.QUESTION.value,
        )
    )
    db.commit()

    owned = client.get(f"/api/conversations/{session_id}/messages", headers=headers)
    assert owned.status_code == 200
    assert [row["content"] for row in owned.json()] == ["Stored question"]

    denied = client.get(
        f"/api/conversations/{session_id}/messages",
        headers={"X-Test-User-Id": str(stranger.id)},
    )
    assert denied.status_code == 404


def test_statistics_archive_restore_and_export(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, owner, stranger, collection = api
    headers = {"X-Test-User-Id": str(owner.id)}
    created = client.post(
        "/api/conversations",
        headers=headers,
        json={"collection_id": str(collection.id), "session_name": "Lifecycle"},
    )
    session_id = created.json()["id"]

    stats = client.get(f"/api/conversations/{session_id}/statistics", headers=headers)
    assert stats.status_code == 200
    assert stats.json()["message_count"] == 0

    archived = client.post(f"/api/conversations/{session_id}/archive", headers=headers)
    assert archived.status_code == 200
    assert archived.json()["is_archived"] is True

    restored = client.post(f"/api/conversations/{session_id}/restore", headers=headers)
    assert restored.status_code == 200
    assert restored.json()["is_archived"] is False

    exported = client.post(f"/api/conversations/{session_id}/export", headers=headers)
    assert exported.status_code == 200
    assert exported.json()["export_format"] == "json"

    denied = client.get(
        f"/api/conversations/{session_id}/statistics",
        headers={"X-Test-User-Id": str(stranger.id)},
    )
    assert denied.status_code == 404


def test_list_conversations_without_user_uuid_is_401(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, _owner, _stranger, _collection = api
    response = client.get("/api/conversations")
    assert response.status_code == 401


def test_create_conversation_rejects_invalid_body(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, owner, _stranger, _collection = api
    response = client.post(
        "/api/conversations",
        headers={"X-Test-User-Id": str(owner.id)},
        json={"session_name": ""},
    )
    assert response.status_code == 422


def test_missing_conversation_is_404(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, owner, _stranger, _collection = api
    response = client.get(f"/api/conversations/{uuid4()}", headers={"X-Test-User-Id": str(owner.id)})
    assert response.status_code == 404


@pytest.mark.xfail(strict=True, reason="bug: https://github.com/manavgup/rag_modulo/issues/1078")
def test_list_conversations_rejects_another_users_id(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, owner, stranger, collection = api
    created = client.post(
        "/api/conversations",
        headers={"X-Test-User-Id": str(owner.id)},
        json={"collection_id": str(collection.id), "session_name": "Private"},
    )
    assert created.status_code == 201
    leaked = client.get(
        "/api/conversations",
        headers={"X-Test-User-Id": str(stranger.id)},
        params={"user_id": str(owner.id)},
    )
    assert leaked.status_code == 403
    assert created.json()["id"] not in [row.get("id") for row in leaked.json()]
