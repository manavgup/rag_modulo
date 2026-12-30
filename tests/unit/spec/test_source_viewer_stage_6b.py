"""Stage 6b: authorized document content fetch by document_id (+ optional page)."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from core.config import get_settings
from rag_solution.core.dependencies import get_db
from rag_solution.models import Base, Collection, File, User, UserCollection
from rag_solution.models.collection import CollectionStatus
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.router.collection_router import router


@pytest.fixture
def content_api(tmp_path: Path) -> Iterator[tuple[TestClient, Session, dict]]:
    storage_root = tmp_path / "storage"
    storage_root.mkdir()
    fixture_pdf = Path("tests/test_data/multi_page_timing.pdf").resolve()
    pdf_copy = storage_root / "owner" / "coll" / "multi_page_timing.pdf"
    pdf_copy.parent.mkdir(parents=True)
    shutil.copy(fixture_pdf, pdf_copy)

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
    document_id = "stage6b-doc-001"

    with session_factory() as db:
        db.add(
            User(id=owner_id, ibm_id="owner", email="owner@test", name="Owner"),
        )
        db.add(User(id=stranger_id, ibm_id="stranger", email="stranger@test", name="Stranger"))
        db.add(
            Collection(
                id=collection_id,
                name="Stage 6b",
                vector_db_name="stage6b",
                status=CollectionStatus.COMPLETED,
                is_private=True,
            )
        )
        db.add(UserCollection(user_id=owner_id, collection_id=collection_id))
        db.add(
            File(
                user_id=owner_id,
                collection_id=collection_id,
                filename="multi_page_timing.pdf",
                file_path=str(pdf_copy),
                file_type="application/pdf",
                document_id=document_id,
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
        "document_id": document_id,
    }
    with TestClient(app) as client:
        with session_factory() as db:
            yield client, db, ctx


@pytest.mark.unit
def test_document_content_authorized_returns_pdf(content_api) -> None:
    client, _db, ctx = content_api
    response = client.get(
        f"/api/collections/{ctx['collection_id']}/documents/{ctx['document_id']}/content",
        params={"page": 2},
        headers={"X-Test-User-Id": str(ctx["owner_id"])},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/pdf")
    assert response.content[:4] == b"%PDF"


@pytest.mark.unit
def test_document_content_unauthorized_user_refused(content_api) -> None:
    client, _db, ctx = content_api
    response = client.get(
        f"/api/collections/{ctx['collection_id']}/documents/{ctx['document_id']}/content",
        headers={"X-Test-User-Id": str(ctx["stranger_id"])},
    )
    assert response.status_code == 404
    assert "access" in response.json()["detail"].lower() or "not found" in response.json()["detail"].lower()


@pytest.mark.unit
def test_document_content_unknown_document_id_404(content_api) -> None:
    client, _db, ctx = content_api
    response = client.get(
        f"/api/collections/{ctx['collection_id']}/documents/missing-doc/content",
        headers={"X-Test-User-Id": str(ctx["owner_id"])},
    )
    assert response.status_code == 404
