"""User repository persistence, lookup, update, and missing-user errors."""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from rag_solution.core.exceptions import AlreadyExistsError, NotFoundError, ValidationError
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.team import Team
from rag_solution.models.user import User
from rag_solution.models.user_team import UserTeam
from rag_solution.repository.user_repository import UserRepository
from rag_solution.schemas.user_schema import UserInput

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

    tables = [LLMProvider.__table__, LLMModel.__table__, User.__table__, Team.__table__, UserTeam.__table__]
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


def _input(**overrides: str) -> UserInput:
    suffix = uuid4().hex
    data = {
        "ibm_id": f"ibm-{suffix}",
        "email": f"{suffix}@example.com",
        "name": "Round Two",
        "role": "user",
    }
    data.update(overrides)
    return UserInput(**data)


def test_create_lookup_update_list_and_delete_user(db: Session) -> None:
    repo = UserRepository(db)
    created = repo.create(_input())
    assert repo.get_by_id(created.id).email == created.email
    assert repo.get_by_ibm_id(created.ibm_id).id == created.id
    assert repo.get_by_email(created.email).id == created.id
    updated = repo.update(created.id, UserInput(ibm_id=created.ibm_id, email=created.email, name="Renamed"))
    assert updated.name == "Renamed"
    assert any(user.id == created.id for user in repo.list_users(skip=0, limit=10))
    assert repo.delete(created.id) is True
    with pytest.raises(NotFoundError):
        repo.get_by_id(created.id)


def test_missing_and_duplicate_users(db: Session) -> None:
    repo = UserRepository(db)
    created = repo.create(_input())
    missing = uuid4()
    with pytest.raises(NotFoundError):
        repo.get_by_id(missing)
    with pytest.raises(NotFoundError):
        repo.get_by_ibm_id("missing-ibm")
    with pytest.raises(NotFoundError):
        repo.get_by_email("missing@example.com")
    with pytest.raises(NotFoundError):
        repo.update(missing, _input())
    assert repo.delete(missing) is False
    # Postgres names the unique index ix_users_ibm_id. SQLite reports the column instead,
    # and the repository maps that message to ValidationError.
    with pytest.raises((AlreadyExistsError, ValidationError)):
        repo.create(_input(ibm_id=created.ibm_id))
    assert repo.get_by_ibm_id(created.ibm_id).id == created.id
    second = repo.create(_input(email=created.email))
    assert second.email == created.email
    assert second.id != created.id
    with pytest.raises((AlreadyExistsError, ValidationError)):
        repo.update(second.id, UserInput(ibm_id=created.ibm_id, email=second.email, name=second.name))
    assert repo.get_by_id(second.id).ibm_id == second.ibm_id
