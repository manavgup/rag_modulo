"""User identity persistence through UserRepository and UserService public methods."""

from __future__ import annotations

from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from core.config import get_settings
from rag_solution.core.exceptions import AlreadyExistsError, NotFoundError
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.team import Team
from rag_solution.models.user import User
from rag_solution.models.user_team import UserTeam
from rag_solution.repository.user_repository import UserRepository
from rag_solution.schemas.user_schema import UserInput
from rag_solution.services.user_service import UserService

pytestmark = pytest.mark.unit


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    engine.dialect.type_compiler_instance.visit_UUID = lambda _type, **_kw: "CHAR(32)"
    for table in (
        LLMProvider.__table__,
        LLMModel.__table__,
        User.__table__,
        Team.__table__,
        UserTeam.__table__,
    ):
        table.create(engine, checkfirst=True)
    session = sessionmaker(bind=engine, autocommit=False, autoflush=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _input(**overrides: object) -> UserInput:
    token = uuid4().hex[:8]
    payload = {
        "ibm_id": f"ibm-{token}",
        "email": f"{token}@example.com",
        "name": "Identity User",
        "role": "user",
    }
    payload.update(overrides)
    return UserInput(**payload)


def test_user_repository_create_lookup_update_list_delete(db: Session) -> None:
    repo = UserRepository(db)
    created = repo.create(_input(email="owner@example.com", ibm_id="ibm-owner"))
    assert created.email == "owner@example.com"
    assert repo.get_by_id(created.id).id == created.id
    assert repo.get_by_email("owner@example.com").id == created.id
    assert repo.get_by_ibm_id("ibm-owner").id == created.id

    updated = repo.update(created.id, _input(email="owner@example.com", ibm_id="ibm-owner", name="Renamed"))
    assert updated.name == "Renamed"
    listed = repo.list_users()
    assert [row.id for row in listed] == [created.id]
    assert repo.delete(created.id) is True
    with pytest.raises(NotFoundError):
        repo.get_by_id(created.id)


@pytest.mark.xfail(strict=True, reason="bug: https://github.com/manavgup/rag_modulo/issues/1081")
def test_duplicate_ibm_id_raises_already_exists(db: Session) -> None:
    repo = UserRepository(db)
    repo.create(_input(email="one@example.com", ibm_id="ibm-dup"))
    with pytest.raises(AlreadyExistsError):
        repo.create(_input(email="two@example.com", ibm_id="ibm-dup"))


def test_user_repository_missing_rows(db: Session) -> None:
    repo = UserRepository(db)
    with pytest.raises(NotFoundError):
        repo.get_by_email("missing@example.com")
    with pytest.raises(NotFoundError):
        repo.update(uuid4(), _input())


def test_user_service_reads_updates_and_lists_persisted_users(db: Session) -> None:
    repo = UserRepository(db)
    created = repo.create(_input(email="svc@example.com", ibm_id="ibm-svc", name="Service User"))
    service = UserService(db, get_settings())

    loaded = service.get_user_by_id(created.id)
    assert loaded.email == "svc@example.com"
    assert service.get_user(created.id).id == created.id
    assert service.get_user_by_email("svc@example.com").id == created.id
    assert service.get_user_by_ibm_id("ibm-svc").name == "Service User"

    updated = service.update_user(
        created.id,
        UserInput(ibm_id="ibm-svc", email="svc@example.com", name="Updated", role="user"),
    )
    assert updated.name == "Updated"
    assert [row.id for row in service.list_users()] == [created.id]

    service.delete_user(created.id)
    with pytest.raises(NotFoundError):
        service.get_user_by_id(created.id)


def test_user_service_missing_lookups_raise(db: Session) -> None:
    service = UserService(db, get_settings())
    with pytest.raises(NotFoundError):
        service.get_user_by_id(uuid4())
    with pytest.raises(NotFoundError):
        service.get_user_by_email("nobody@example.com")
    with pytest.raises(NotFoundError):
        service.get_user_by_ibm_id("missing-ibm")
