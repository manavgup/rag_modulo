"""ConversationService public session and message behavior on a real SQLite database."""

from __future__ import annotations

from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from core.config import get_settings
from rag_solution.core.exceptions import NotFoundError, ValidationError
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
    MessageMetadata,
    MessageRole,
    MessageType,
    SessionStatus,
)
from rag_solution.services.conversation_service import ConversationService
from rag_solution.services.question_service import QuestionService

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
    user = User(id=uuid4(), ibm_id=f"ibm-{uuid4()}", email=f"{uuid4().hex[:8]}@example.com", name="Chat User")
    collection = Collection(
        id=uuid4(),
        name="Chat Collection",
        vector_db_name=f"chat_{uuid4().hex[:8]}",
        status=CollectionStatus.COMPLETED,
        is_private=True,
    )
    session.add_all([user, collection])
    session.commit()
    return user, collection


def _service(session: Session) -> ConversationService:
    settings = get_settings()
    return ConversationService(session, settings, ConversationRepository(session), QuestionService(session, settings))


@pytest.mark.asyncio
async def test_create_get_list_update_and_delete_session(db: Session) -> None:
    user, collection = _seed(db)
    other, _ = _seed(db)
    service = _service(db)
    created = await service.create_session(
        ConversationSessionInput(user_id=user.id, collection_id=collection.id, session_name="Atlas chat")
    )
    assert created.session_name == "Atlas chat"
    assert created.user_id == user.id

    loaded = await service.get_session(created.id, user.id)
    assert loaded.id == created.id

    with pytest.raises(NotFoundError):
        await service.get_session(created.id, other.id)

    listed = await service.list_sessions(user.id)
    assert [row.id for row in listed] == [created.id]
    filtered = await service.list_sessions(user.id, collection_id=uuid4())
    assert filtered == []

    updated = await service.update_session(created.id, user.id, {"session_name": "Renamed", "metadata": {"k": "v"}})
    assert updated.session_name == "Renamed"
    stored = db.get(ConversationSession, created.id)
    assert stored is not None
    assert stored.session_metadata == {"k": "v"}

    with pytest.raises(NotFoundError):
        await service.update_session(created.id, other.id, {"session_name": "Nope"})

    deleted = await service.delete_session(created.id, user.id)
    assert deleted is True
    with pytest.raises(NotFoundError):
        await service.get_session(created.id, user.id)
    with pytest.raises(NotFoundError):
        await service.get_session(uuid4(), user.id)


@pytest.mark.asyncio
async def test_add_and_get_messages_enforce_owner(db: Session) -> None:
    user, collection = _seed(db)
    service = _service(db)
    created = await service.create_session(
        ConversationSessionInput(user_id=user.id, collection_id=collection.id, session_name="Messages")
    )
    message = await service.add_message(
        ConversationMessageInput(
            session_id=created.id,
            content="What was Atlas FY2024 net income?",
            role=MessageRole.USER,
            message_type=MessageType.QUESTION,
            metadata=MessageMetadata(conversation_aware=True),
        )
    )
    assert message.content.startswith("What was Atlas")
    rows = db.query(ConversationMessage).filter(ConversationMessage.session_id == created.id).all()
    assert len(rows) == 1

    owned = await service.get_messages(created.id, user.id)
    assert [row.content for row in owned] == [message.content]
    empty = await service.create_session(
        ConversationSessionInput(user_id=user.id, collection_id=collection.id, session_name="Empty")
    )
    assert await service.get_messages(empty.id, user.id) == []


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="bug: #1092")
async def test_get_messages_hides_unowned_and_missing_sessions(db: Session) -> None:
    user, collection = _seed(db)
    stranger, _ = _seed(db)
    service = _service(db)
    created = await service.create_session(
        ConversationSessionInput(user_id=user.id, collection_id=collection.id, session_name="Messages")
    )
    await service.add_message(
        ConversationMessageInput(
            session_id=created.id,
            content="Private question",
            role=MessageRole.USER,
            message_type=MessageType.QUESTION,
        )
    )
    with pytest.raises(NotFoundError):
        await service.get_messages(created.id, stranger.id)
    with pytest.raises(NotFoundError):
        await service.get_messages(uuid4(), user.id)
    with pytest.raises(NotFoundError):
        service.get_session_messages(created.id, stranger.id)


@pytest.mark.asyncio
async def test_add_message_missing_session_raises(db: Session) -> None:
    service = _service(db)
    with pytest.raises(NotFoundError):
        await service.add_message(
            ConversationMessageInput(
                session_id=uuid4(),
                content="hello",
                role=MessageRole.USER,
                message_type=MessageType.QUESTION,
            )
        )


@pytest.mark.asyncio
async def test_archive_restore_and_search_sessions(db: Session) -> None:
    user, collection = _seed(db)
    service = _service(db)
    created = await service.create_session(
        ConversationSessionInput(user_id=user.id, collection_id=collection.id, session_name="Archive me")
    )
    archived = await service.archive_session(created.id, user.id)
    assert archived.is_archived is True
    restored = await service.restore_session(created.id, user.id)
    assert restored.is_archived is False
    found = service.search_sessions(user.id, "Archive")
    assert [row.id for row in found] == [created.id]
    stats = await service.get_session_statistics(created.id, user.id)
    assert stats.message_count == 0
    assert SessionStatus.ACTIVE.value == "active"
    exported = await service.export_session(created.id, user.id, "json")
    assert exported["export_format"] == "json"
    assert exported["session_data"].id == created.id
    with pytest.raises(ValidationError):
        await service.export_session(created.id, user.id, "pdf")
    owned = service.get_user_sessions(user.id)
    assert [row.id for row in owned] == [created.id]
    messages = service.get_session_messages(created.id, user.id)
    assert messages == []
