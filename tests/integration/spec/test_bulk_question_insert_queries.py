"""Acceptance: bulk question insert does not refresh each row."""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from rag_solution.models.collection import Collection
from rag_solution.models.file import File  # noqa: F401
from rag_solution.models.llm_model import LLMModel  # noqa: F401
from rag_solution.models.llm_provider import LLMProvider  # noqa: F401
from rag_solution.models.question import SuggestedQuestion
from rag_solution.models.user import User
from rag_solution.models.user_collection import UserCollection
from rag_solution.repository.question_repository import QuestionRepository
from rag_solution.schemas.collection_schema import CollectionStatus

pytestmark = pytest.mark.integration

QUESTION_COUNT = 15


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
        pytest.skip(f"Postgres required for question insert acceptance: {exc}")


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


def _seed_collection(session: Session):
    user_id = uuid4()
    collection_id = uuid4()
    session.add(
        User(
            id=user_id,
            ibm_id=f"questions-{user_id}",
            email=f"questions-{user_id.hex[:8]}@example.com",
            name="Question User",
            role="admin",
        )
    )
    session.flush()
    session.add(
        Collection(
            id=collection_id,
            name=f"Questions {collection_id.hex[:8]}",
            vector_db_name=f"questions_{collection_id.hex[:8]}",
            status=CollectionStatus.CREATED,
            is_private=True,
        )
    )
    session.flush()
    session.add(UserCollection(user_id=user_id, collection_id=collection_id))
    session.commit()
    return collection_id


def test_bulk_question_insert_does_not_refresh_each_row(db_session: Session, query_counter: QueryCounter) -> None:
    collection_id = _seed_collection(db_session)
    questions = [
        SuggestedQuestion(
            collection_id=collection_id,
            question=f"What is Atlas FY2024 fact number {i}?",
        )
        for i in range(QUESTION_COUNT)
    ]
    repo = QuestionRepository(db_session)
    query_counter.statements.clear()
    query_counter.enabled = True
    stored = repo.create_questions(collection_id, questions)
    loaded = [(row.id, row.question, row.created_at) for row in stored]
    query_counter.enabled = False

    inserts = [stmt for stmt in query_counter.statements if stmt.upper().startswith("INSERT")]
    selects = [stmt for stmt in query_counter.statements if stmt.upper().startswith("SELECT")]
    assert len(stored) == QUESTION_COUNT
    assert all(item[0] is not None and item[2] is not None for item in loaded)
    assert [item[1] for item in loaded] == [question.question for question in questions]
    assert len(inserts) == 1, query_counter.statements
    assert selects == [], selects

    fetched = repo.get_questions_by_collection(collection_id)
    assert len(fetched) == QUESTION_COUNT
    assert {row.question for row in fetched} == {question.question for question in questions}
