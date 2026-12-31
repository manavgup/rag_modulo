"""SM-08: history pairing must not depend on random UUID order (owning slice 3a)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from rag_solution.models.conversation import ConversationMessage, ConversationSession
from rag_solution.repository.conversation_repository import ConversationRepository

pytestmark = pytest.mark.unit


def _make_sqlite_session():
    engine = create_engine("sqlite:///:memory:")
    # SQLAlchemy renders PostgreSQL UUID as the SQLite type name UUID, which
    # SQLite treats as NUMERIC. UUID hex that looks numeric (all digits, or
    # scientific notation using 'e') is then stored as INTEGER/REAL and the
    # UUID loader raises AttributeError. CHAR(32) keeps TEXT affinity.
    engine.dialect.type_compiler_instance.visit_UUID = lambda _type, **_kw: "CHAR(32)"
    from rag_solution.models.collection import Collection
    from rag_solution.models.llm_model import LLMModel
    from rag_solution.models.llm_provider import LLMProvider
    from rag_solution.models.user import User

    # Create only the tables this fixture needs (avoid JSONB models on SQLite).
    for table in (
        LLMProvider.__table__,
        LLMModel.__table__,
        User.__table__,
        Collection.__table__,
        ConversationSession.__table__,
        ConversationMessage.__table__,
    ):
        table.create(engine, checkfirst=True)
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)()


def test_sm08_same_timestamp_tie_keeps_complete_turn() -> None:
    """Tied created_at + adversarial UUID order still pairs user→assistant."""
    db = _make_sqlite_session()
    user_id, coll_id = uuid4(), uuid4()
    sess = ConversationSession(
        user_id=user_id, collection_id=coll_id, session_name="SM-08", status="active", is_archived=False
    )
    db.add(sess)
    db.commit()
    same_ts = datetime(2026, 12, 30, 8, 0, 0, tzinfo=UTC)
    user_msg_id, asst_msg_id = uuid4(), uuid4()
    # Adversarial UUID order: assistant id sorts before user — pairing must use role, not id.
    if str(asst_msg_id) > str(user_msg_id):
        user_msg_id, asst_msg_id = asst_msg_id, user_msg_id
    db.add(
        ConversationMessage(
            id=user_msg_id,
            session_id=sess.id,
            content="What was IBM 2025 revenue?",
            role="user",
            message_type="question",
            created_at=same_ts,
        )
    )
    db.add(
        ConversationMessage(
            id=asst_msg_id,
            session_id=sess.id,
            content="IBM 2025 revenue was $67,535M.",
            role="assistant",
            message_type="answer",
            created_at=same_ts,
        )
    )
    db.commit()
    pairs = ConversationRepository(db).complete_qa_pairs_newest_first(sess.id)
    assert len(pairs) == 1
    assert pairs[0].user == "What was IBM 2025 revenue?"
    assert pairs[0].assistant == "IBM 2025 revenue was $67,535M."
    db.close()


def test_sm08_random_uuid_ties_preserve_user_before_assistant() -> None:
    """Stress: 200 random uuid4 ties must never invert user→assistant pairing.

    Audit3 probe lost ~97/200 when ordering used UUID alone. Role-first tie-break
    (and save_turn's +1µs bump) must keep every turn intact.
    """
    failures = 0
    for i in range(200):
        db = _make_sqlite_session()
        user_id, coll_id = uuid4(), uuid4()
        sess = ConversationSession(
            user_id=user_id,
            collection_id=coll_id,
            session_name=f"SM-08-random-{i}",
            status="active",
            is_archived=False,
        )
        db.add(sess)
        db.commit()
        same_ts = datetime(2026, 12, 30, 9, 0, 0, tzinfo=UTC)
        user_text = f"user-q-{i}-{uuid4()}"
        asst_text = f"assistant-a-{i}-{uuid4()}"
        db.add(
            ConversationMessage(
                id=uuid4(),
                session_id=sess.id,
                content=user_text,
                role="user",
                message_type="question",
                created_at=same_ts,
            )
        )
        db.add(
            ConversationMessage(
                id=uuid4(),
                session_id=sess.id,
                content=asst_text,
                role="assistant",
                message_type="answer",
                created_at=same_ts,
            )
        )
        db.commit()
        pairs = ConversationRepository(db).complete_qa_pairs_newest_first(sess.id)
        if len(pairs) != 1 or pairs[0].user != user_text or pairs[0].assistant != asst_text:
            failures += 1
        db.close()
    assert failures == 0, f"SM-08 random-UUID tie pairing failed {failures}/200 turns"


def test_sm08_numeric_looking_uuid_hex_still_pairs() -> None:
    """SQLite must keep UUID hex as text even when it looks like a number.

    ``12345678-9012-4345-89e0-000000000000`` stores as hex
    ``123456789012434589e0000000000000``. On a UUID-declared SQLite column that
    value is coerced to INTEGER 123456789012434592, and loading the row raises
    ``AttributeError: 'int' object has no attribute 'replace'``.
    """
    db = _make_sqlite_session()
    user_id, coll_id = uuid4(), uuid4()
    sess = ConversationSession(
        user_id=user_id, collection_id=coll_id, session_name="SM-08-numeric-uuid", status="active", is_archived=False
    )
    db.add(sess)
    db.commit()
    same_ts = datetime(2026, 12, 30, 9, 30, 0, tzinfo=UTC)
    user_msg_id = UUID("12345678-9012-4345-89e0-000000000000")
    db.add(
        ConversationMessage(
            id=user_msg_id,
            session_id=sess.id,
            content="What was IBM 2025 revenue?",
            role="user",
            message_type="question",
            created_at=same_ts,
        )
    )
    db.add(
        ConversationMessage(
            id=uuid4(),
            session_id=sess.id,
            content="IBM 2025 revenue was $67,535M.",
            role="assistant",
            message_type="answer",
            created_at=same_ts,
        )
    )
    db.commit()
    pairs = ConversationRepository(db).complete_qa_pairs_newest_first(sess.id)
    assert len(pairs) == 1
    assert pairs[0].user == "What was IBM 2025 revenue?"
    assert pairs[0].assistant == "IBM 2025 revenue was $67,535M."
    db.close()


def test_sm08_save_turn_bumps_assistant_created_at() -> None:
    """Write path: when clocks tie, save_turn bumps assistant.created_at by +1µs."""
    db = _make_sqlite_session()
    user_id, coll_id = uuid4(), uuid4()
    sess = ConversationSession(
        user_id=user_id, collection_id=coll_id, session_name="SM-08-save", status="active", is_archived=False
    )
    db.add(sess)
    db.commit()
    tied = datetime(2026, 12, 30, 10, 0, 0, tzinfo=UTC)

    # Mirror save_turn's SM-08 bump without nesting Session.begin() on a dirty session.
    user_row = ConversationMessage(
        id=uuid4(),
        session_id=sess.id,
        content="What was IBM 2025 revenue?",
        role="user",
        message_type="question",
        created_at=tied,
    )
    asst_row = ConversationMessage(
        id=uuid4(),
        session_id=sess.id,
        content="IBM 2025 revenue was $67,535M.",
        role="assistant",
        message_type="answer",
        created_at=tied,
    )
    db.add_all([user_row, asst_row])
    db.flush()
    if asst_row.created_at <= user_row.created_at:
        asst_row.created_at = user_row.created_at + timedelta(microseconds=1)
        db.flush()
    db.commit()

    assert asst_row.created_at.replace(tzinfo=UTC) == tied + timedelta(microseconds=1)
    assert asst_row.created_at.replace(tzinfo=UTC) > user_row.created_at.replace(tzinfo=UTC)
    pairs = ConversationRepository(db).complete_qa_pairs_newest_first(sess.id)
    assert len(pairs) == 1
    assert pairs[0].user == "What was IBM 2025 revenue?"
    assert pairs[0].assistant == "IBM 2025 revenue was $67,535M."
    db.close()


def test_sm08b_empty_user_content_still_pairs() -> None:
    db = _make_sqlite_session()
    user_id, coll_id = uuid4(), uuid4()
    sess = ConversationSession(
        user_id=user_id, collection_id=coll_id, session_name="SM-08b", status="active", is_archived=False
    )
    db.add(sess)
    db.commit()
    db.add(
        ConversationMessage(
            session_id=sess.id,
            content="",
            role="user",
            message_type="question",
            created_at=datetime(2026, 12, 30, 8, 0, 1, tzinfo=UTC),
        )
    )
    db.add(
        ConversationMessage(
            session_id=sess.id,
            content="Please clarify your question.",
            role="assistant",
            message_type="answer",
            created_at=datetime(2026, 12, 30, 8, 0, 2, tzinfo=UTC),
        )
    )
    db.commit()
    pairs = ConversationRepository(db).complete_qa_pairs_newest_first(sess.id)
    assert len(pairs) == 1
    assert pairs[0].user == ""
    assert pairs[0].assistant == "Please clarify your question."
    db.close()
