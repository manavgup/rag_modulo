"""Collection routes enforce authentication, ownership, and documented status codes."""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from rag_solution.core.dependencies import get_db
from rag_solution.models.collection import Collection
from rag_solution.models.conversation import ConversationMessage, ConversationSession, ConversationSummary
from rag_solution.models.file import File
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.podcast import Podcast
from rag_solution.models.question import SuggestedQuestion
from rag_solution.models.user import User
from rag_solution.models.user_collection import UserCollection
from rag_solution.router.collection_router import router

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
def api(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, object, object]]:
    monkeypatch.setattr(
        "vectordbs.factory.VectorStoreFactory.get_datastore",
        lambda _self, _name: type(
            "Store",
            (),
            {
                "create_collection": lambda *_args, **_kwargs: None,
                "delete_collection": lambda *_args, **_kwargs: None,
            },
        )(),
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
        SuggestedQuestion.__table__,
        ConversationSession.__table__,
        ConversationMessage.__table__,
        ConversationSummary.__table__,
        Podcast.__table__,
    ]
    for table in reversed(tables):
        table.drop(engine, checkfirst=True)
    for table in tables:
        table.create(engine, checkfirst=True)
    factory = sessionmaker(bind=engine)
    db = factory()
    owner = User(ibm_id=f"owner-{uuid4()}", email=f"{uuid4()}@example.com", name="Owner")
    stranger = User(ibm_id=f"stranger-{uuid4()}", email=f"{uuid4()}@example.com", name="Stranger")
    db.add_all([owner, stranger])
    db.commit()
    owner_id = owner.id
    stranger_id = stranger.id
    db.close()

    app = FastAPI()

    @app.middleware("http")
    async def inject_user(request, call_next):
        user_uuid = request.headers.get("X-Test-User-Id")
        if not user_uuid:
            request.state.user = {}
        elif use_postgres:
            request.state.user = {"uuid": user_uuid}
        else:
            # SQLite cannot bind the string user id that Postgres accepts.
            request.state.user = {"uuid": UUID(user_uuid)}
        return await call_next(request)

    app.include_router(router)

    def override_db() -> Iterator[Session]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        yield client, owner_id, stranger_id

    for table in reversed(tables):
        table.drop(engine, checkfirst=True)
    engine.dispose()


def test_owner_can_create_list_get_and_delete_collection(api: tuple[TestClient, object, object]) -> None:
    client, owner_id, _stranger = api
    headers = {"X-Test-User-Id": str(owner_id)}
    created = client.post(
        "/api/collections",
        json={"name": f"round2-{uuid4()}", "is_private": True},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    collection_id = created.json()["id"]
    listed = client.get("/api/collections", headers=headers)
    assert listed.status_code == 200
    assert any(item["id"] == collection_id for item in listed.json())
    fetched = client.get(f"/api/collections/{collection_id}", headers=headers)
    assert fetched.status_code == 200
    deleted = client.delete(f"/api/collections/{collection_id}", headers=headers)
    assert deleted.status_code == 204
    missing = client.get(f"/api/collections/{collection_id}", headers=headers)
    assert missing.status_code == 404


def test_collection_routes_reject_missing_auth_stranger_and_invalid_body(
    api: tuple[TestClient, object, object],
) -> None:
    client, owner_id, stranger_id = api
    owner_headers = {"X-Test-User-Id": str(owner_id)}
    created = client.post(
        "/api/collections",
        json={"name": f"private-{uuid4()}", "is_private": True},
        headers=owner_headers,
    )
    assert created.status_code == 200, created.text
    collection_id = created.json()["id"]

    invalid = client.post("/api/collections", json={"is_private": True}, headers=owner_headers)
    assert invalid.status_code == 422

    stranger = client.get(f"/api/collections/{collection_id}", headers={"X-Test-User-Id": str(stranger_id)})
    assert stranger.status_code in {403, 404}

    missing = client.get(f"/api/collections/{uuid4()}", headers=owner_headers)
    assert missing.status_code == 404


@pytest.mark.xfail(strict=True, reason="bug: #1133")
def test_empty_collection_file_list_is_empty(api: tuple[TestClient, object, object]) -> None:
    client, owner_id, _stranger = api
    headers = {"X-Test-User-Id": str(owner_id)}
    created = client.post(
        "/api/collections",
        json={"name": f"empty-{uuid4()}", "is_private": True},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    files = client.get(f"/api/collections/{created.json()['id']}/files", headers=headers)
    assert files.status_code == 200
    assert files.json() == []


@pytest.mark.xfail(strict=True, reason="bug: #1134")
def test_unauthenticated_collection_list_is_401(api: tuple[TestClient, object, object]) -> None:
    client, _owner_id, _stranger = api
    unauthenticated = client.get("/api/collections")
    assert unauthenticated.status_code == 401
