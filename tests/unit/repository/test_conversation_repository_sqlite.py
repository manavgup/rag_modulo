"""ConversationRepository persistence on a real SQLite database."""

from __future__ import annotations

from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from rag_solution.core.exceptions import NotFoundError
from rag_solution.models.collection import Collection
from rag_solution.models.conversation import ConversationMessage, ConversationSession, ConversationSummary
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.user import User
from rag_solution.repository.conversation_repository import ConversationRepository
from rag_solution.schemas.collection_schema import CollectionStatus
from rag_solution.schemas.conversation_schema import (
    ConversationMessageInput,
    ConversationSessionInput,
    ConversationSummaryInput,
    MessageMetadata,
    MessageRole,
    MessageType,
    SummarizationStrategy,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    engine.dialect.type_compiler_instance.visit_UUID = lambda _type, **_kw: "CHAR(32)"

    from sqlalchemy import event

    @event.listens_for(engine, "connect")
    def _fk(dbapi_connection, _record) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    for table in (
        LLMProvider.__table__,
        LLMModel.__table__,
        User.__table__,
        Collection.__table__,
        ConversationSession.__table__,
        ConversationMessage.__table__,
        ConversationSummary.__table__,
    ):
        table.create(engine, checkfirst=True)
    session = sessionmaker(bind=engine, autocommit=False, autoflush=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _seed(session: Session) -> tuple[User, Collection]:
    user = User(id=uuid4(), ibm_id=f"ibm-{uuid4()}", email=f"{uuid4().hex[:8]}@example.com", name="Repo User")
    collection = Collection(
        id=uuid4(),
        name="Repo Collection",
        vector_db_name=f"repo_{uuid4().hex[:8]}",
        status=CollectionStatus.COMPLETED,
        is_private=True,
    )
    session.add_all([user, collection])
    session.commit()
    return user, collection


def test_session_and_message_round_trip(db: Session) -> None:
    user, collection = _seed(db)
    repo = ConversationRepository(db)
    created = repo.create_session(
        ConversationSessionInput(user_id=user.id, collection_id=collection.id, session_name="Repo session")
    )
    loaded = repo.get_session_by_id(created.id)
    assert loaded.session_name == "Repo session"
    owned = repo.get_session_for_user(created.id, user.id)
    assert owned is not None
    assert repo.get_session_for_user(created.id, uuid4()) is None
    stranger_id = uuid4()
    assert repo.get_session_for_user(created.id, stranger_id) is None

    listed = repo.get_sessions_by_user(user.id)
    assert [row.id for row in listed] == [created.id]
    by_collection = repo.get_sessions_by_collection(collection.id)
    assert [row.id for row in by_collection] == [created.id]

    updated = repo.update_session(created.id, {"session_name": "Updated repo session"})
    assert updated.session_name == "Updated repo session"

    message = repo.create_message(
        ConversationMessageInput(
            session_id=created.id,
            content="Hello",
            role=MessageRole.USER,
            message_type=MessageType.QUESTION,
        )
    )
    messages = repo.get_messages_by_session(created.id)
    assert [row.content for row in messages] == ["Hello"]
    assert repo.get_message_by_id(message.id).content == "Hello"

    assert repo.delete_session(created.id) is True
    with pytest.raises(NotFoundError):
        repo.get_session_by_id(created.id)


def test_create_session_missing_user_raises_not_found(db: Session) -> None:
    _user, collection = _seed(db)
    repo = ConversationRepository(db)
    with pytest.raises(NotFoundError):
        repo.create_session(
            ConversationSessionInput(user_id=uuid4(), collection_id=collection.id, session_name="Orphan")
        )


def test_missing_session_and_message_raise(db: Session) -> None:
    repo = ConversationRepository(db)
    with pytest.raises(NotFoundError):
        repo.get_session_by_id(uuid4())
    with pytest.raises(NotFoundError):
        repo.update_session(uuid4(), {"session_name": "Nope"})
    with pytest.raises(NotFoundError):
        repo.delete_session(uuid4())
    with pytest.raises(NotFoundError):
        repo.get_message_by_id(uuid4())


def test_message_and_summary_mutations(db: Session) -> None:
    user, collection = _seed(db)
    repo = ConversationRepository(db)
    created = repo.create_session(
        ConversationSessionInput(user_id=user.id, collection_id=collection.id, session_name="Mutations")
    )
    message = repo.create_message(
        ConversationMessageInput(
            session_id=created.id,
            content="Original",
            role=MessageRole.USER,
            message_type=MessageType.QUESTION,
            metadata=MessageMetadata(conversation_aware=True),
            token_count=4,
        )
    )
    updated = repo.update_message(message.id, {"content": "Edited", "token_count": 6})
    assert updated.content == "Edited"
    recent = repo.get_recent_messages(created.id, count=5)
    assert [row.content for row in recent] == ["Edited"]
    assert repo.get_token_usage_by_session(created.id) == 6

    summary = repo.create_summary(
        ConversationSummaryInput(
            session_id=created.id,
            message_count_to_summarize=1,
            strategy=SummarizationStrategy.FULL_CONVERSATION,
        )
    )
    assert summary.session_id == created.id
    loaded = repo.get_summary_by_id(summary.id)
    assert loaded.id == summary.id
    listed = repo.get_summaries_by_session(created.id)
    assert [row.id for row in listed] == [summary.id]
    latest = repo.get_latest_summary_by_session(created.id)
    assert latest is not None
    assert latest.id == summary.id
    changed = repo.update_summary(summary.id, {"summary_text": "Atlas income summary", "tokens_saved": 12})
    assert changed.summary_text == "Atlas income summary"
    assert repo.count_summaries_by_session(created.id) == 1
    assert repo.delete_message(message.id) is True
    assert repo.delete_summary(summary.id) is True
    with pytest.raises(NotFoundError):
        repo.update_message(message.id, {"content": "gone"})
    with pytest.raises(NotFoundError):
        repo.create_message(
            ConversationMessageInput(
                session_id=uuid4(),
                content="orphan",
                role=MessageRole.USER,
                message_type=MessageType.QUESTION,
            )
        )
