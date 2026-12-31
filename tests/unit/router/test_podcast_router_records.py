"""Podcast routes return owned records and serve stored audio."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from core.config import get_settings
from rag_solution.core.dependencies import get_db
from rag_solution.models.collection import Collection
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.podcast import Podcast
from rag_solution.models.user import User
from rag_solution.models.user_collection import UserCollection
from rag_solution.router.podcast_router import router
from rag_solution.schemas.podcast_schema import AudioFormat, PodcastDuration, PodcastStatus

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
def api(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[tuple[TestClient, object, object, object, sessionmaker, Path]]:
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

    settings = get_settings()
    settings.podcast_local_storage_path = str(tmp_path)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as client:
        yield client, owner_id, stranger_id, collection_id, factory, tmp_path

    for table in reversed(tables):
        table.drop(engine, checkfirst=True)
    engine.dispose()


def _insert_podcast(
    factory: sessionmaker, owner_id, collection_id, status: PodcastStatus, audio_url: str | None
) -> str:
    db = factory()
    row = Podcast(
        user_id=owner_id,
        collection_id=collection_id,
        title="Quarterly briefing",
        duration=PodcastDuration.SHORT,
        status=status,
        voice_settings={},
        host_voice="alloy",
        expert_voice="onyx",
        audio_format=AudioFormat.MP3,
        audio_url=audio_url,
        transcript="HOST: Hello.\nEXPERT: Revenue rose.",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    podcast_id = str(row.podcast_id)
    db.close()
    return podcast_id


def test_owner_can_read_list_and_delete_a_podcast(
    api: tuple[TestClient, object, object, object, sessionmaker, Path],
) -> None:
    client, owner_id, stranger_id, collection_id, factory, _storage = api
    podcast_id = _insert_podcast(factory, owner_id, collection_id, PodcastStatus.QUEUED, None)
    headers = {"X-Test-User-Id": str(owner_id)}
    fetched = client.get(f"/api/podcasts/{podcast_id}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["title"] == "Quarterly briefing"
    listed = client.get("/api/podcasts/", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["total_count"] == 1
    stranger = client.get(f"/api/podcasts/{podcast_id}", headers={"X-Test-User-Id": str(stranger_id)})
    assert stranger.status_code == 403
    deleted = client.delete(f"/api/podcasts/{podcast_id}", headers=headers)
    assert deleted.status_code == 204
    missing = client.get(f"/api/podcasts/{podcast_id}", headers=headers)
    assert missing.status_code == 404


def test_audio_is_served_in_full_and_by_range(
    api: tuple[TestClient, object, object, object, sessionmaker, Path],
) -> None:
    client, owner_id, _stranger, collection_id, factory, storage = api
    podcast_id = _insert_podcast(
        factory,
        owner_id,
        collection_id,
        PodcastStatus.COMPLETED,
        f"/podcasts/{owner_id}/audio.mp3",
    )
    audio = storage / str(owner_id) / podcast_id / "audio.mp3"
    audio.parent.mkdir(parents=True)
    audio.write_bytes(b"0123456789")
    headers = {"X-Test-User-Id": str(owner_id)}
    full = client.get(f"/api/podcasts/{podcast_id}/audio", headers=headers)
    assert full.status_code == 200, full.text
    assert full.content == b"0123456789"
    partial = client.get(f"/api/podcasts/{podcast_id}/audio", headers={**headers, "Range": "bytes=2-5"})
    assert partial.status_code == 206, partial.text
    assert partial.content == b"2345"
    bad_range = client.get(f"/api/podcasts/{podcast_id}/audio", headers={**headers, "Range": "bytes=9-2"})
    assert bad_range.status_code == 416


def test_audio_rejects_podcast_that_is_not_ready(
    api: tuple[TestClient, object, object, object, sessionmaker, Path],
) -> None:
    client, owner_id, _stranger, collection_id, factory, _storage = api
    podcast_id = _insert_podcast(factory, owner_id, collection_id, PodcastStatus.QUEUED, None)
    response = client.get(f"/api/podcasts/{podcast_id}/audio", headers={"X-Test-User-Id": str(owner_id)})
    assert response.status_code == 400


def test_completed_podcast_without_audio_file_is_404(
    api: tuple[TestClient, object, object, object, sessionmaker, Path],
) -> None:
    client, owner_id, _stranger, collection_id, factory, _storage = api
    headers = {"X-Test-User-Id": str(owner_id)}
    no_url = _insert_podcast(factory, owner_id, collection_id, PodcastStatus.COMPLETED, None)
    assert client.get(f"/api/podcasts/{no_url}/audio", headers=headers).status_code == 404
    missing_file = _insert_podcast(
        factory,
        owner_id,
        collection_id,
        PodcastStatus.COMPLETED,
        f"/podcasts/{owner_id}/missing.mp3",
    )
    assert client.get(f"/api/podcasts/{missing_file}/audio", headers=headers).status_code == 404


def test_range_parser_rejects_empty_bounds() -> None:
    from rag_solution.router.podcast_router import _parse_range_header

    assert _parse_range_header("bytes=-", 10) is None
    assert _parse_range_header("bytes=1-2-3", 10) is None
