"""Collection service creates, lists, updates, and deletes collections."""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from core.config import get_settings
from rag_solution.core.exceptions import AlreadyExistsError, NotFoundError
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
from rag_solution.schemas.collection_schema import CollectionInput, CollectionStatus
from rag_solution.services.collection_service import CollectionService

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
def service(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[CollectionService, object]]:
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
    db = sessionmaker(bind=engine)()
    user = User(ibm_id=f"ibm-{uuid4()}", email=f"{uuid4()}@example.com", name="Owner")
    db.add(user)
    db.commit()
    user_id = user.id
    try:
        yield CollectionService(db, get_settings()), user_id
    finally:
        db.close()
        for table in reversed(tables):
            table.drop(engine, checkfirst=True)
        engine.dispose()


def test_collection_service_lifecycle(service: tuple[CollectionService, object]) -> None:
    collections, user_id = service
    name = f"service-{uuid4()}"
    creator = user_id if not _postgres_available() else str(user_id)
    created = collections.create_collection(CollectionInput(name=name, is_private=True), creator_user_id=creator)
    assert created.name == name
    assert collections.get_collection(created.id).id == created.id
    assert collections.user_can_query(user_id, created.id) is True
    assert any(item.id == created.id for item in collections.get_user_collections(user_id))
    updated = collections.update_collection(
        created.id,
        CollectionInput(name=f"{name}-renamed", is_private=True, users=[user_id]),
    )
    assert updated.name.endswith("-renamed")
    collections.update_collection_status(created.id, CollectionStatus.COMPLETED)
    assert collections.get_collection(created.id).status == CollectionStatus.COMPLETED
    assert collections.delete_collection(created.id) is True
    with pytest.raises(NotFoundError):
        collections.get_collection(created.id)


def test_collection_service_rejects_duplicate_and_missing(service: tuple[CollectionService, object]) -> None:
    collections, user_id = service
    name = f"dup-{uuid4()}"
    creator = user_id if not _postgres_available() else str(user_id)
    collections.create_collection(CollectionInput(name=name, is_private=True), creator_user_id=creator)
    with pytest.raises(AlreadyExistsError):
        collections.create_collection(CollectionInput(name=name, is_private=False), creator_user_id=creator)
    missing = uuid4()
    with pytest.raises(NotFoundError):
        collections.get_collection(missing)
    assert collections.user_can_query(user_id, missing) is False
    summary = collections.cleanup_orphaned_vector_collections()
    assert isinstance(summary, dict)


@pytest.mark.asyncio
async def test_collection_with_a_file_and_empty_reindex(
    service: tuple[CollectionService, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeMilvusCollection:
        def __init__(self, _name: str) -> None:
            return None

        def query(self, **_kwargs):
            return [{"document_id": "doc-notes"}, {"document_id": "doc-notes"}]

    monkeypatch.setattr("pymilvus.Collection", FakeMilvusCollection)
    collections, user_id = service
    creator = user_id if not _postgres_available() else str(user_id)
    created = collections.create_collection(
        CollectionInput(name=f"files-{uuid4()}", is_private=True),
        creator_user_id=creator,
    )
    db = collections.db
    db.add(
        File(
            user_id=user_id,
            collection_id=created.id,
            filename="notes.txt",
            file_path="/tmp/notes.txt",
            file_type="text/plain",
            document_id="doc-notes",
        )
    )
    db.commit()
    loaded = collections.get_collection(created.id)
    assert loaded.files
    assert loaded.files[0].filename == "notes.txt"
    assert loaded.files[0].chunk_count == 2
    empty = collections.create_collection(
        CollectionInput(name=f"empty-{uuid4()}", is_private=True),
        creator_user_id=creator,
    )
    await collections.reindex_collection(empty.id, user_id)
    assert collections.get_collection(empty.id).status == CollectionStatus.COMPLETED
    with pytest.raises(NotFoundError):
        await collections.reindex_collection(uuid4(), user_id)
