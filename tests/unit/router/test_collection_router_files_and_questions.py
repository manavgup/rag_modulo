"""Collection file, question, and membership routes follow the documented status codes."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from core.config import get_settings
from rag_solution.core.dependencies import get_db
from rag_solution.models.collection import Collection
from rag_solution.models.conversation import ConversationMessage, ConversationSession, ConversationSummary
from rag_solution.models.file import File
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.podcast import Podcast
from rag_solution.models.question import SuggestedQuestion
from rag_solution.models.team import Team
from rag_solution.models.user import User
from rag_solution.models.user_collection import UserCollection
from rag_solution.models.user_team import UserTeam
from rag_solution.router.collection_router import router

pytestmark = pytest.mark.unit

POSTGRES_URL = os.environ.get(
    "RAG_TEST_POSTGRES_URL",
    "postgresql://raguser:ragpass@localhost:5432/rag_round2",
)
FILE_BYTES = b"owner collection bytes\n"
FILE_NAME = "notes.txt"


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
) -> Iterator[tuple[TestClient, object, object, sessionmaker, Path]]:
    monkeypatch.setattr(
        "vectordbs.factory.VectorStoreFactory.get_datastore",
        lambda _self, _name: type(
            "Store",
            (),
            {
                "create_collection": lambda *_args, **_kwargs: None,
                "delete_collection": lambda *_args, **_kwargs: None,
                "list_collections": lambda *_args, **_kwargs: [],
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
        Team.__table__,
        UserTeam.__table__,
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
            request.state.user = {"uuid": UUID(user_uuid)}
        return await call_next(request)

    app.include_router(router)

    def override_db() -> Iterator[Session]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    settings = get_settings()
    settings.file_storage_path = str(tmp_path)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as client:
        yield client, owner_id, stranger_id, factory, tmp_path

    for table in reversed(tables):
        table.drop(engine, checkfirst=True)
    engine.dispose()


def _create_collection(client: TestClient, owner_id) -> str:
    created = client.post(
        "/api/collections",
        json={"name": f"files-{uuid4()}", "is_private": True},
        headers={"X-Test-User-Id": str(owner_id)},
    )
    assert created.status_code == 200, created.text
    return created.json()["id"]


def _store_file(factory: sessionmaker, owner_id, collection_id: str, storage: Path) -> str:
    stored = storage / FILE_NAME
    stored.write_bytes(FILE_BYTES)
    db = factory()
    row = File(
        user_id=owner_id,
        collection_id=UUID(collection_id),
        filename=FILE_NAME,
        file_path=str(stored),
        file_type="text/plain",
        document_id="doc-notes",
        file_metadata={},
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    file_id = str(row.id)
    db.close()
    return file_id


def test_owner_can_manage_questions_users_and_files(
    api: tuple[TestClient, object, object, sessionmaker, Path],
) -> None:
    client, owner_id, stranger_id, factory, storage = api
    headers = {"X-Test-User-Id": str(owner_id)}
    collection_id = _create_collection(client, owner_id)

    created_question = client.post(
        f"/api/collections/{collection_id}/questions",
        json={"collection_id": collection_id, "question": "What was quarterly revenue?"},
        headers=headers,
    )
    assert created_question.status_code == 200, created_question.text
    question_id = created_question.json()["id"]
    listed_questions = client.get(f"/api/collections/{collection_id}/questions", headers=headers)
    assert listed_questions.status_code == 200
    assert any(item["id"] == question_id for item in listed_questions.json())

    users = client.get(f"/api/collections/{collection_id}/users", headers=headers)
    assert users.status_code == 200, users.text
    assert users.json()

    file_id = _store_file(factory, owner_id, collection_id, storage)
    files = client.get(f"/api/collections/{collection_id}/files", headers=headers)
    assert files.status_code == 200, files.text
    assert FILE_NAME in files.json()

    path_response = client.get(f"/api/collections/{collection_id}/files/{FILE_NAME}", headers=headers)
    assert path_response.status_code == 200, path_response.text
    assert path_response.json()["file_path"].endswith(FILE_NAME)

    download = client.get(f"/api/collections/{collection_id}/files/{FILE_NAME}/download", headers=headers)
    assert download.status_code == 200, download.text
    assert download.content == FILE_BYTES

    content = client.get(
        f"/api/collections/{collection_id}/documents/doc-notes/content",
        headers=headers,
        params={"page": 1},
    )
    assert content.status_code == 200, content.text
    assert content.content == FILE_BYTES

    stranger_download = client.get(
        f"/api/collections/{collection_id}/files/{FILE_NAME}/download",
        headers={"X-Test-User-Id": str(stranger_id)},
    )
    assert stranger_download.status_code == 404

    deleted_file = client.delete(f"/api/collections/{collection_id}/documents/{file_id}", headers=headers)
    assert deleted_file.status_code == 204


def test_collection_file_and_question_routes_reject_missing_records(
    api: tuple[TestClient, object, object, sessionmaker, Path],
) -> None:
    client, owner_id, _stranger, _factory, _storage = api
    headers = {"X-Test-User-Id": str(owner_id)}
    collection_id = _create_collection(client, owner_id)

    invalid_question = client.post(
        f"/api/collections/{collection_id}/questions",
        json={"collection_id": collection_id, "question": "short"},
        headers=headers,
    )
    assert invalid_question.status_code == 422

    missing_file = client.get(
        f"/api/collections/{collection_id}/files/absent.txt/download",
        headers=headers,
    )
    assert missing_file.status_code == 404

    unauthenticated = client.get(f"/api/collections/{collection_id}/files/{FILE_NAME}/download")
    assert unauthenticated.status_code == 401

    debug = client.post(
        "/api/collections/debug-form-data",
        data={"collection_name": "debug"},
        headers=headers,
    )
    assert debug.status_code == 200, debug.text
    assert debug.json()["collection_name"] == "debug"


@pytest.mark.xfail(strict=True, reason="bug: #1150")
def test_delete_question_returns_204(api: tuple[TestClient, object, object, sessionmaker, Path]) -> None:
    client, owner_id, _stranger, _factory, _storage = api
    headers = {"X-Test-User-Id": str(owner_id)}
    collection_id = _create_collection(client, owner_id)
    created = client.post(
        f"/api/collections/{collection_id}/questions",
        json={"collection_id": collection_id, "question": "What was quarterly revenue?"},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    deleted = client.delete(
        f"/api/collections/{collection_id}/questions/{created.json()['id']}",
        headers=headers,
    )
    assert deleted.status_code == 204


@pytest.mark.xfail(strict=True, reason="bug: #1151")
def test_delete_missing_question_returns_404(api: tuple[TestClient, object, object, sessionmaker, Path]) -> None:
    client, owner_id, _stranger, _factory, _storage = api
    headers = {"X-Test-User-Id": str(owner_id)}
    collection_id = _create_collection(client, owner_id)
    missing = client.delete(f"/api/collections/{collection_id}/questions/{uuid4()}", headers=headers)
    assert missing.status_code == 404


@pytest.mark.xfail(strict=True, reason="bug: #1153")
def test_delete_missing_document_returns_404(api: tuple[TestClient, object, object, sessionmaker, Path]) -> None:
    client, owner_id, _stranger, _factory, _storage = api
    headers = {"X-Test-User-Id": str(owner_id)}
    collection_id = _create_collection(client, owner_id)
    missing = client.delete(f"/api/collections/{collection_id}/documents/{uuid4()}", headers=headers)
    assert missing.status_code == 404


def test_collection_debug_membership_and_missing_upload_paths(
    api: tuple[TestClient, object, object, sessionmaker, Path],
) -> None:
    client, owner_id, _stranger, _factory, _storage = api
    headers = {"X-Test-User-Id": str(owner_id)}
    collection_id = _create_collection(client, owner_id)

    debug_db = client.post(
        "/api/collections/debug-form-data-with-db",
        data={"collection_name": "debug-db"},
        headers=headers,
    )
    assert debug_db.status_code == 200, debug_db.text
    assert debug_db.json()["db_connected"] is True

    listed = client.get("/api/collections/test", headers=headers)
    assert listed.status_code == 200, listed.text

    cleared = client.delete(f"/api/collections/{collection_id}/questions", headers=headers)
    assert cleared.status_code == 204

    missing_upload = client.post(f"/api/collections/{collection_id}/documents", headers=headers)
    assert missing_upload.status_code == 422

    missing_reindex = client.post(f"/api/collections/{uuid4()}/reindex", headers=headers)
    assert missing_reindex.status_code in {404, 500}

    removed = client.delete(f"/api/collections/{collection_id}/users", headers=headers)
    assert removed.status_code == 204


def test_owner_can_upload_and_delete_a_text_file(
    api: tuple[TestClient, object, object, sessionmaker, Path],
) -> None:
    client, owner_id, _stranger, _factory, _storage = api
    headers = {"X-Test-User-Id": str(owner_id)}
    collection_id = _create_collection(client, owner_id)
    # The upload response is returned before background ingestion. Ingestion needs
    # the embedding provider and vector store, which this unit fixture does not run.
    quiet = TestClient(client.app, raise_server_exceptions=False)
    uploaded = quiet.post(
        f"/api/collections/{collection_id}/documents",
        headers=headers,
        files=[("files", ("upload.txt", b"uploaded revenue notes", "text/plain"))],
    )
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()[0]["filename"] == "upload.txt"
    deleted = client.request(
        "DELETE",
        f"/api/collections/{collection_id}/files",
        headers=headers,
        json={"filenames": ["upload.txt"]},
    )
    assert deleted.status_code in {200, 204}, deleted.text

    created_with_files = quiet.post(
        "/api/collections/with-files",
        headers=headers,
        data={"collection_name": f"with-files-{uuid4()}", "is_private": "true"},
        files=[("files", ("bundle.txt", b"bundle notes", "text/plain"))],
    )
    assert created_with_files.status_code == 200, created_with_files.text

    reindexed = quiet.post(f"/api/collections/{collection_id}/reindex", headers=headers)
    assert reindexed.status_code == 200, reindexed.text
    assert reindexed.json()["status"] == "reindexing_started"

    unauthenticated_upload = client.post(f"/api/collections/{collection_id}/documents")
    assert unauthenticated_upload.status_code in {401, 422}
    cleanup = client.post("/api/collections/cleanup-orphaned", headers=headers)
    assert cleanup.status_code == 200, cleanup.text

    unauthenticated_get = client.get(f"/api/collections/{collection_id}")
    assert unauthenticated_get.status_code == 401


@pytest.mark.xfail(strict=True, reason="bug: #1155")
def test_missing_file_path_returns_404(api: tuple[TestClient, object, object, sessionmaker, Path]) -> None:
    client, owner_id, _stranger, _factory, _storage = api
    headers = {"X-Test-User-Id": str(owner_id)}
    collection_id = _create_collection(client, owner_id)
    missing = client.get(f"/api/collections/{collection_id}/files/absent.txt", headers=headers)
    assert missing.status_code == 404


@pytest.mark.xfail(strict=True, reason="bug: #1156")
def test_delete_missing_files_returns_404(api: tuple[TestClient, object, object, sessionmaker, Path]) -> None:
    client, owner_id, _stranger, _factory, _storage = api
    headers = {"X-Test-User-Id": str(owner_id)}
    collection_id = _create_collection(client, owner_id)
    missing = client.request(
        "DELETE",
        f"/api/collections/{collection_id}/files",
        headers=headers,
        json={"filenames": ["absent.txt"]},
    )
    assert missing.status_code == 404


@pytest.mark.xfail(strict=True, reason="bug: #1157")
def test_missing_file_metadata_returns_404(api: tuple[TestClient, object, object, sessionmaker, Path]) -> None:
    client, owner_id, _stranger, _factory, _storage = api
    headers = {"X-Test-User-Id": str(owner_id)}
    collection_id = _create_collection(client, owner_id)
    missing = client.put(
        f"/api/collections/{collection_id}/files/{uuid4()}/metadata",
        headers=headers,
        json={"source": "pdf"},
    )
    assert missing.status_code == 404


@pytest.mark.xfail(strict=True, reason="bug: #1111")
def test_update_file_metadata_persists(
    api: tuple[TestClient, object, object, sessionmaker, Path],
) -> None:
    client, owner_id, _stranger, factory, storage = api
    headers = {"X-Test-User-Id": str(owner_id)}
    collection_id = _create_collection(client, owner_id)
    file_id = _store_file(factory, owner_id, collection_id, storage)
    updated = client.put(
        f"/api/collections/{collection_id}/files/{file_id}/metadata",
        headers=headers,
        json={"source": "pdf"},
    )
    assert updated.status_code == 200, updated.text
