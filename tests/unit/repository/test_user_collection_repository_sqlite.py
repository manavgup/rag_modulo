"""User-collection membership persistence and access checks on SQLite."""

from __future__ import annotations

from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from rag_solution.core.exceptions import AlreadyExistsError, NotFoundError
from rag_solution.models.collection import Collection
from rag_solution.models.file import File
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.user import User
from rag_solution.models.user_collection import UserCollection
from rag_solution.repository.user_collection_repository import UserCollectionRepository
from rag_solution.schemas.collection_schema import CollectionStatus
from rag_solution.services.user_collection_service import UserCollectionService

pytestmark = pytest.mark.unit


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    engine.dialect.type_compiler_instance.visit_UUID = lambda _type, **_kw: "CHAR(32)"
    for table in (
        LLMProvider.__table__,
        LLMModel.__table__,
        User.__table__,
        Collection.__table__,
        File.__table__,
        UserCollection.__table__,
    ):
        table.create(engine, checkfirst=True)
    session = sessionmaker(bind=engine, autocommit=False, autoflush=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _seed(session: Session) -> tuple[User, User, Collection]:
    owner = User(id=uuid4(), ibm_id="owner", email="owner@example.com", name="Owner")
    stranger = User(id=uuid4(), ibm_id="stranger", email="stranger@example.com", name="Stranger")
    collection = Collection(
        id=uuid4(),
        name="Shared",
        vector_db_name="shared_coll",
        status=CollectionStatus.COMPLETED,
        is_private=True,
    )
    session.add_all([owner, stranger, collection])
    session.commit()
    return owner, stranger, collection


def test_membership_add_list_access_and_remove(db: Session) -> None:
    owner, stranger, collection = _seed(db)
    repo = UserCollectionRepository(db)
    assert repo.add_user_to_collection(owner.id, collection.id) is True
    assert repo.user_has_access(owner.id, collection.id) is True
    assert repo.user_has_access(stranger.id, collection.id) is False

    listed = repo.get_user_collections(owner.id)
    assert [row.id for row in listed] == [collection.id]
    members = repo.get_collection_users(collection.id)
    assert len(members) == 1
    loaded = repo.get_user_collection(owner.id, collection.id)
    assert loaded.collection_id == collection.id

    service = UserCollectionService(db)
    service.verify_user_access(owner.id, collection.id)
    with pytest.raises(NotFoundError):
        service.verify_user_access(stranger.id, collection.id)

    repo.add_user_to_collection(owner.id, collection.id)
    rows = db.query(UserCollection).filter(UserCollection.user_id == owner.id).all()
    assert len(rows) == 1

    assert repo.remove_user_from_collection(owner.id, collection.id) is True
    assert repo.user_has_access(owner.id, collection.id) is False


@pytest.mark.xfail(strict=True, reason="bug: https://github.com/manavgup/rag_modulo/issues/1080")
def test_missing_membership_raises_not_found(db: Session) -> None:
    owner, _stranger, collection = _seed(db)
    repo = UserCollectionRepository(db)
    with pytest.raises(NotFoundError):
        repo.get_user_collection(owner.id, collection.id)


@pytest.mark.xfail(strict=True, reason="bug: https://github.com/manavgup/rag_modulo/issues/1085")
def test_duplicate_membership_raises_already_exists(db: Session) -> None:
    owner, _stranger, collection = _seed(db)
    repo = UserCollectionRepository(db)
    assert repo.add_user_to_collection(owner.id, collection.id) is True
    with pytest.raises(AlreadyExistsError):
        repo.add_user_to_collection(owner.id, collection.id)


def test_membership_missing_user_or_collection_raises(db: Session) -> None:
    owner, _stranger, collection = _seed(db)
    repo = UserCollectionRepository(db)
    with pytest.raises(NotFoundError):
        repo.add_user_to_collection(uuid4(), collection.id)
    with pytest.raises(NotFoundError):
        repo.add_user_to_collection(owner.id, uuid4())
    with pytest.raises(NotFoundError):
        repo.remove_user_from_collection(owner.id, collection.id)
