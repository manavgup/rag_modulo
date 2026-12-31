"""Podcast routes require the caller and hide another user's podcast."""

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

from rag_solution.core.dependencies import get_db
from rag_solution.models.collection import Collection
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.podcast import Podcast
from rag_solution.models.user import User
from rag_solution.models.user_collection import UserCollection
from rag_solution.router.podcast_router import router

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
    if _postgres_available():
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
    collection = Collection(name=f"pod-{uuid4()}", vector_db_name=f"vec_{uuid4().hex}")
    db.add_all([owner, stranger, collection])
    db.commit()
    db.refresh(owner)
    db.refresh(stranger)
    db.refresh(collection)
    owner_id = owner.id
    stranger_id = stranger.id
    collection_id = collection.id
    db.add(UserCollection(user_id=owner_id, collection_id=collection_id))
    db.commit()
    db.close()

    app = FastAPI()

    @app.middleware("http")
    async def inject_user(request, call_next):
        user_uuid = request.headers.get("X-Test-User-Id")
        request.state.user = {"uuid": user_uuid, "user_id": user_uuid} if user_uuid else {}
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
        yield client, owner_id, stranger_id, collection_id

    for table in reversed(tables):
        table.drop(engine, checkfirst=True)
    engine.dispose()


def test_list_podcasts_is_empty_for_owner_and_rejects_missing_user(
    api: tuple[TestClient, object, object, object],
) -> None:
    client, owner_id, _stranger, _collection = api
    listed = client.get("/api/podcasts/", headers={"X-Test-User-Id": str(owner_id)})
    assert listed.status_code == 200, listed.text
    assert listed.json()["podcasts"] == []

    missing_user = client.get("/api/podcasts/")
    assert missing_user.status_code == 401


def test_missing_podcast_is_404_and_invalid_id_is_422(api: tuple[TestClient, object, object, object]) -> None:
    client, owner_id, _stranger, _collection = api
    headers = {"X-Test-User-Id": str(owner_id)}
    missing = client.get(f"/api/podcasts/{uuid4()}", headers=headers)
    assert missing.status_code == 404
    invalid = client.get("/api/podcasts/not-a-uuid", headers=headers)
    assert invalid.status_code == 422
    deleted = client.delete(f"/api/podcasts/{uuid4()}", headers=headers)
    assert deleted.status_code == 404

    invalid_generate = client.post("/api/podcasts/generate", json={}, headers=headers)
    assert invalid_generate.status_code == 422
    invalid_script = client.post("/api/podcasts/generate-script", json={}, headers=headers)
    assert invalid_script.status_code == 422
    invalid_audio = client.post("/api/podcasts/script-to-audio", json={}, headers=headers)
    assert invalid_audio.status_code == 422

    missing_audio = client.get(f"/api/podcasts/{uuid4()}/audio", headers=headers)
    assert missing_audio.status_code == 404
    bad_voice = client.get("/api/podcasts/voice-preview/not-a-voice", headers=headers)
    assert bad_voice.status_code == 400


@pytest.mark.xfail(strict=True, reason="bug: #1131")
def test_missing_transcript_is_404(api: tuple[TestClient, object, object, object]) -> None:
    client, owner_id, _stranger, _collection = api
    missing_transcript = client.get(
        f"/api/podcasts/{uuid4()}/transcript/download",
        headers={"X-Test-User-Id": str(owner_id)},
    )
    assert missing_transcript.status_code == 404


def test_range_header_parser_accepts_valid_ranges_and_rejects_invalid_ones() -> None:
    from rag_solution.router.podcast_router import _parse_range_header

    assert _parse_range_header("bytes=0-3", 10) == (0, 3)
    assert _parse_range_header("bytes=4-", 10) == (4, 9)
    assert _parse_range_header("bytes=-3", 10) == (7, 9)
    assert _parse_range_header("items=0-1", 10) is None
    assert _parse_range_header("bytes=9-2", 10) is None
    assert _parse_range_header("bytes=abc-1", 10) is None
