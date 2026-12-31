"""Acceptance: file upload does not re-SELECT the inserted file row."""

from __future__ import annotations

import io
import os
from collections.abc import Iterator
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks, UploadFile
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from starlette.datastructures import Headers

from rag_solution.models.collection import Collection
from rag_solution.models.file import File  # noqa: F401
from rag_solution.models.llm_model import LLMModel  # noqa: F401
from rag_solution.models.llm_provider import LLMProvider  # noqa: F401
from rag_solution.models.user import User
from rag_solution.models.user_collection import UserCollection
from rag_solution.schemas.collection_schema import CollectionStatus

pytestmark = pytest.mark.integration


def _postgres_url() -> str:
    user = os.getenv("COLLECTIONDB_USER", "rag_modulo_user")
    password = os.getenv("COLLECTIONDB_PASS", "rag_modulo_password")
    host = os.getenv("COLLECTIONDB_HOST", "localhost")
    port = os.getenv("COLLECTIONDB_PORT", "5432")
    name = os.getenv("COLLECTIONDB_NAME", "rag_modulo")
    return f"postgresql://{user}:{password}@{host}:{port}/{name}"


@pytest.fixture(scope="module")
def postgres_available() -> None:
    try:
        engine = create_engine(_postgres_url())
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine.dispose()
    except Exception as exc:  # pragma: no cover - environment gate
        pytest.skip(f"Postgres required for upload query-budget acceptance: {exc}")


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


@pytest.fixture
def db_session(postgres_available: None) -> Iterator[Session]:
    engine = create_engine(_postgres_url())
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _seed(session: Session) -> dict:
    user_id = uuid4()
    collection_id = uuid4()
    session.add(
        User(
            id=user_id,
            ibm_id=f"upload-{user_id}",
            email=f"upload-{user_id.hex[:8]}@example.com",
            name="Upload User",
            role="admin",
        )
    )
    session.flush()
    session.add(
        Collection(
            id=collection_id,
            name=f"Upload {collection_id.hex[:8]}",
            vector_db_name=f"upload_{collection_id.hex[:8]}",
            status=CollectionStatus.CREATED,
            is_private=True,
        )
    )
    session.flush()
    session.add(UserCollection(user_id=user_id, collection_id=collection_id))
    session.commit()
    return {"user_id": user_id, "collection_id": collection_id}


def _file_selects(statements: list[str]) -> list[str]:
    return [stmt for stmt in statements if "FROM files" in stmt or "from files" in stmt]


def test_upload_reuses_inserted_file_record(db_session: Session, query_counter: QueryCounter) -> None:
    from core.config import get_settings
    from rag_solution.services.collection_service import CollectionService

    ids = _seed(db_session)
    upload = UploadFile(
        filename="atlas.txt",
        file=io.BytesIO(b"Atlas FY2024 net income was CAD 10 million."),
        headers=Headers({"content-type": "text/plain"}),
    )

    with patch("rag_solution.services.collection_service.VectorStoreFactory") as factory:
        factory.return_value.get_datastore.return_value = Mock()
        service = CollectionService(db_session, get_settings())
        query_counter.statements.clear()
        query_counter.enabled = True
        records = service._upload_files_and_trigger_processing(
            [upload],
            ids["user_id"],
            ids["collection_id"],
            "upload_vector",
            Mock(spec=BackgroundTasks),
        )
        query_counter.enabled = False

    file_inserts = [stmt for stmt in query_counter.statements if stmt.upper().startswith("INSERT INTO FILES")]
    file_selects = _file_selects(query_counter.statements)
    assert len(records) == 1
    assert records[0].filename == "atlas.txt"
    assert records[0].file_path
    assert len(file_inserts) == 1, query_counter.statements
    assert file_selects == [], file_selects

    path = service.file_management_service.get_file_path(ids["collection_id"], "atlas.txt")
    assert str(path) == records[0].file_path
