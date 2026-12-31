"""Collection repository persistence against a real database session."""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from rag_solution.core.exceptions import NotFoundError
from rag_solution.models.collection import Collection
from rag_solution.models.conversation import ConversationMessage, ConversationSession, ConversationSummary
from rag_solution.models.file import File
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.podcast import Podcast
from rag_solution.models.question import SuggestedQuestion
from rag_solution.models.user import User
from rag_solution.models.user_collection import UserCollection
from rag_solution.repository.collection_repository import CollectionRepository
from rag_solution.schemas.collection_schema import CollectionInput, CollectionStatus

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
def db() -> Iterator[Session]:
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
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        for table in reversed(tables):
            table.drop(engine, checkfirst=True)
        engine.dispose()


def _user(db: Session) -> User:
    user = User(ibm_id=f"ibm-{uuid4()}", email=f"{uuid4()}@example.com", name="Owner")
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_create_get_update_list_and_delete_collection(db: Session) -> None:
    owner = _user(db)
    repo = CollectionRepository(db)
    created = repo.create(
        CollectionInput(name=f"alpha-{uuid4()}", is_private=True, users=[owner.id]),
        "vec_alpha",
    )
    assert created.name.startswith("alpha-")
    assert created.vector_db_name == "vec_alpha"
    assert repo.get(created.id).id == created.id
    assert repo.get_by_name(created.name) is not None
    assert repo.get_by_id_scalar(created.id) is not None
    assert [item.id for item in repo.get_user_collections(owner.id)] == [created.id]

    repo.update_status(created.id, CollectionStatus.COMPLETED)
    assert repo.get(created.id).status == CollectionStatus.COMPLETED
    renamed = repo.update(created.id, {"name": "renamed-collection"})
    assert renamed.name == "renamed-collection"
    assert any(item.id == created.id for item in repo.list(skip=0, limit=10))
    assert any(item.id == created.id for item in repo.get_all_collections())
    db.query(UserCollection).filter(UserCollection.collection_id == created.id).delete()
    db.commit()
    assert repo.delete(created.id) is True
    with pytest.raises(NotFoundError):
        repo.get(created.id)


@pytest.mark.xfail(strict=True, reason="bug: #1109")
def test_delete_removes_collection_that_still_has_members(db: Session) -> None:
    owner = _user(db)
    repo = CollectionRepository(db)
    created = repo.create(
        CollectionInput(name=f"members-{uuid4()}", is_private=True, users=[owner.id]),
        "vec_members",
    )
    assert repo.delete(created.id) is True
    with pytest.raises(NotFoundError):
        repo.get(created.id)


def test_missing_collection_operations(db: Session) -> None:
    repo = CollectionRepository(db)
    missing = uuid4()
    with pytest.raises(NotFoundError):
        repo.get(missing)
    with pytest.raises(NotFoundError):
        repo.update_status(missing, CollectionStatus.ERROR)
    with pytest.raises(NotFoundError):
        repo.update(missing, {"name": "nope"})
    assert repo.delete(missing) is False
    assert repo.get_by_name("does-not-exist") is None
    assert repo.get_by_id_scalar(missing) is None
    assert repo.get_user_collections(uuid4()) == []
