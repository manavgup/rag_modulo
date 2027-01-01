"""Conversation service persists sessions, messages, archive, and ownership."""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from core.config import get_settings
from rag_solution.core.exceptions import NotFoundError
from rag_solution.models.collection import Collection
from rag_solution.models.conversation import ConversationMessage, ConversationSession, ConversationSummary
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.question import SuggestedQuestion
from rag_solution.models.user import User
from rag_solution.repository.conversation_repository import ConversationRepository
from rag_solution.schemas.conversation_schema import (
    ConversationMessageInput,
    ConversationSessionInput,
    MessageRole,
    MessageType,
    SessionStatus,
)
from rag_solution.services.conversation_service import ConversationService
from rag_solution.services.question_service import QuestionService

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
def service() -> Iterator[tuple[ConversationService, object, object, object]]:
    if _postgres_available():
        engine = create_engine(POSTGRES_URL)
    else:
        engine = create_engine(
            "sqlite+pysqlite://",
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
        engine.dialect.type_compiler_instance.visit_UUID = lambda _type, **_kw: "CHAR(32)"
        engine.dialect.type_compiler_instance.visit_JSONB = lambda _type, **_kw: "JSON"

        @event.listens_for(engine, "connect")
        def _fk(dbapi_connection, _record):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")

    tables = [
        LLMProvider.__table__,
        LLMModel.__table__,
        User.__table__,
        Collection.__table__,
        ConversationSession.__table__,
        ConversationMessage.__table__,
        ConversationSummary.__table__,
        SuggestedQuestion.__table__,
    ]
    for table in reversed(tables):
        table.drop(engine, checkfirst=True)
    for table in tables:
        table.create(engine, checkfirst=True)
    db = sessionmaker(bind=engine)()
    owner = User(ibm_id=f"owner-{uuid4()}", email=f"{uuid4()}@example.com", name="Owner")
    stranger = User(ibm_id=f"stranger-{uuid4()}", email=f"{uuid4()}@example.com", name="Stranger")
    collection = Collection(name=f"chat-{uuid4()}", vector_db_name=f"vec_{uuid4().hex}")
    db.add_all([owner, stranger, collection])
    db.commit()
    try:
        yield (
            ConversationService(db, get_settings(), ConversationRepository(db), QuestionService(db, get_settings())),
            owner.id,
            stranger.id,
            collection.id,
        )
    finally:
        db.close()
        for table in reversed(tables):
            table.drop(engine, checkfirst=True)
        engine.dispose()


@pytest.mark.asyncio
async def test_conversation_lifecycle_and_ownership(
    service: tuple[ConversationService, object, object, object],
) -> None:
    conversations, owner_id, stranger_id, collection_id = service
    created = await conversations.create_session(
        ConversationSessionInput(
            user_id=owner_id,
            collection_id=collection_id,
            session_name="Revenue questions",
        )
    )
    fetched = await conversations.get_session(created.id, owner_id)
    assert fetched.session_name == "Revenue questions"
    with pytest.raises(NotFoundError):
        await conversations.get_session(created.id, stranger_id)
    with pytest.raises(NotFoundError):
        await conversations.archive_session(created.id, stranger_id)
    with pytest.raises(NotFoundError):
        await conversations.restore_session(created.id, stranger_id)
    assert conversations.get_session_messages(uuid4(), owner_id) == []
    updated = await conversations.update_session(
        created.id,
        owner_id,
        {"session_name": "Renamed chat", "metadata": {"topic": "revenue"}},
    )
    assert updated.session_name == "Renamed chat"
    message = await conversations.add_message(
        ConversationMessageInput(
            session_id=created.id,
            content="What was quarterly revenue?",
            role=MessageRole.USER,
            message_type=MessageType.QUESTION,
        )
    )
    assert message.content == "What was quarterly revenue?"
    messages = await conversations.get_messages(created.id, owner_id)
    assert messages
    listed = await conversations.list_sessions(owner_id, collection_id=collection_id)
    assert any(item.id == created.id for item in listed)
    assert conversations.search_sessions(owner_id, "Renamed")
    assert conversations.get_user_sessions(owner_id, status=SessionStatus.ACTIVE)
    archived = await conversations.archive_session(created.id, owner_id)
    assert archived.is_archived is True
    restored = await conversations.restore_session(created.id, owner_id)
    assert restored.is_archived is False
    stats = await conversations.get_session_statistics(created.id, owner_id)
    assert stats.user_messages >= 1
    exported = await conversations.export_session(created.id, owner_id)
    assert exported
    assert conversations.get_session_messages(created.id, owner_id)
    context = await conversations.build_context_from_messages(created.id, messages)
    assert context is not None
    name = await conversations.generate_conversation_name(created.id, owner_id)
    assert name
    empty = await conversations.create_session(
        ConversationSessionInput(user_id=owner_id, collection_id=collection_id, session_name="Empty chat")
    )
    assert await conversations.generate_conversation_name(empty.id, owner_id) == "New Conversation"
    assert conversations._generate_simple_name_from_questions([]) == "New Conversation"
    long_name = conversations._generate_simple_name_from_questions(
        ["What was the quarterly revenue forecast for the northern region last year?"]
    )
    assert long_name
    updated_name = await conversations.update_conversation_name(created.id, owner_id)
    assert updated_name
    renamed = await conversations.update_all_conversation_names(owner_id)
    assert isinstance(renamed, dict)
    assert conversations.cleanup_expired_sessions() >= 0
    assert await conversations.delete_session(created.id, owner_id) is True
    with pytest.raises(NotFoundError):
        await conversations.get_session(created.id, owner_id)
