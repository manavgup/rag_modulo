"""Acceptance: collection status updates do not JOIN users and files."""

from __future__ import annotations

import os
from collections.abc import Iterator
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from rag_solution.core.exceptions import NotFoundError
from rag_solution.models.collection import Collection
from rag_solution.models.file import File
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
        pytest.skip(f"Postgres required for collection status acceptance: {exc}")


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
            ibm_id=f"status-{user_id}",
            email=f"status-{user_id.hex[:8]}@example.com",
            name="Status User",
            role="admin",
        )
    )
    session.flush()
    session.add(
        Collection(
            id=collection_id,
            name=f"Status {collection_id.hex[:8]}",
            vector_db_name=f"status_{collection_id.hex[:8]}",
            status=CollectionStatus.CREATED,
            is_private=True,
        )
    )
    session.flush()
    session.add(UserCollection(user_id=user_id, collection_id=collection_id))
    session.add(
        File(
            user_id=user_id,
            collection_id=collection_id,
            filename="atlas.txt",
            file_path="/tmp/atlas.txt",
            file_type="text/plain",
            document_id="atlas-doc",
            file_metadata={},
        )
    )
    session.commit()
    return {"user_id": user_id, "collection_id": collection_id}


def _join_selects(statements: list[str]) -> list[str]:
    return [stmt for stmt in statements if "JOIN" in stmt.upper() and stmt.upper().startswith("SELECT")]


def test_status_updates_skip_collection_joins(db_session: Session, query_counter: QueryCounter) -> None:
    from core.config import get_settings
    from rag_solution.services.collection_service import CollectionService

    ids = _seed(db_session)
    with patch("rag_solution.services.collection_service.VectorStoreFactory") as factory:
        factory.return_value.get_datastore.return_value = Mock()
        service = CollectionService(db_session, get_settings())
        query_counter.statements.clear()
        query_counter.enabled = True
        service.update_collection_status(ids["collection_id"], CollectionStatus.PROCESSING)
        service.update_collection_status(ids["collection_id"], CollectionStatus.COMPLETED)
        query_counter.enabled = False

        service._get_batch_document_chunk_counts = Mock(return_value={"atlas-doc": 1})
        collection = service.get_collection(ids["collection_id"])

    updates = [stmt for stmt in query_counter.statements if stmt.upper().startswith("UPDATE")]
    assert _join_selects(query_counter.statements) == [], query_counter.statements
    assert len(updates) == 2, query_counter.statements
    assert collection.status == CollectionStatus.COMPLETED
    assert collection.user_ids == [ids["user_id"]]
    assert [file.filename for file in collection.files] == ["atlas.txt"]

    with pytest.raises(NotFoundError):
        service.update_collection_status(uuid4(), CollectionStatus.ERROR)
