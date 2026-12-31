"""Issue 311: collection file download requires auth and collection membership."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from core.config import get_settings
from rag_solution.core.dependencies import get_db
from rag_solution.models import Base, Collection, File, User, UserCollection
from rag_solution.models.collection import CollectionStatus
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.router.collection_router import router

FILE_BYTES = b"issue-311-owner-bytes\n"
FILE_NAME = "owner notes.txt"


@pytest.fixture
def download_api(tmp_path: Path) -> Iterator[tuple[TestClient, dict]]:
    storage_root = tmp_path / "storage"
    stored_file = storage_root / "owner" / "coll" / FILE_NAME
    stored_file.parent.mkdir(parents=True)
    stored_file.write_bytes(FILE_BYTES)

    engine = create_engine(
        "sqlite+pysqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _fk(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    tables = [
        LLMProvider.__table__,
        User.__table__,
        Collection.__table__,
        UserCollection.__table__,
        File.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    session_factory = sessionmaker(bind=engine)

    owner_id = uuid4()
    stranger_id = uuid4()
    collection_id = uuid4()

    with session_factory() as db:
        db.add(User(id=owner_id, ibm_id="owner", email="owner@test", name="Owner"))
        db.add(User(id=stranger_id, ibm_id="stranger", email="stranger@test", name="Stranger"))
        db.add(
            Collection(
                id=collection_id,
                name="Issue 311",
                vector_db_name="issue311",
                status=CollectionStatus.COMPLETED,
                is_private=True,
            )
        )
        db.add(UserCollection(user_id=owner_id, collection_id=collection_id))
        db.add(
            File(
                user_id=owner_id,
                collection_id=collection_id,
                filename=FILE_NAME,
                file_path=str(stored_file),
                file_type="text/plain",
                document_id="issue-311-doc",
                file_metadata={},
            )
        )
        db.commit()

    app = FastAPI()

    @app.middleware("http")
    async def inject_test_user(request, call_next):
        user_uuid = request.headers.get("X-Test-User-Id")
        request.state.user = {"uuid": user_uuid} if user_uuid else {}
        return await call_next(request)

    app.include_router(router)

    def override_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    test_settings = get_settings()
    test_settings.file_storage_path = str(storage_root)

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: test_settings

    ctx = {
        "owner_id": owner_id,
        "stranger_id": stranger_id,
        "collection_id": collection_id,
        "filename": FILE_NAME,
    }
    with TestClient(app) as client:
        yield client, ctx


def _download_url(ctx: dict) -> str:
    return f"/api/collections/{ctx['collection_id']}/files/{ctx['filename']}/download"


@pytest.mark.unit
def test_owner_can_download_file_bytes(download_api) -> None:
    client, ctx = download_api
    response = client.get(_download_url(ctx), headers={"X-Test-User-Id": str(ctx["owner_id"])})
    assert response.status_code == 200
    assert response.content == FILE_BYTES


@pytest.mark.unit
def test_other_user_download_is_refused(download_api) -> None:
    client, ctx = download_api
    response = client.get(_download_url(ctx), headers={"X-Test-User-Id": str(ctx["stranger_id"])})
    assert response.status_code == 404
    assert FILE_BYTES not in response.content


@pytest.mark.unit
def test_unauthenticated_download_is_rejected(download_api) -> None:
    client, ctx = download_api
    response = client.get(_download_url(ctx))
    assert response.status_code == 401
    assert FILE_BYTES not in response.content
