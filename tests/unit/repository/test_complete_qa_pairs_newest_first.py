"""INV-09: complete_qa_pairs_newest_first keeps newest turns past 1000 messages."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from rag_solution.models.conversation import ConversationMessage, ConversationSession
from rag_solution.repository.conversation_repository import ConversationRepository

pytestmark = pytest.mark.unit


def _sqlite_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    from rag_solution.models.collection import Collection
    from rag_solution.models.conversation import ConversationSummary
    from rag_solution.models.user import User

    for tbl in (
        User.__table__,
        Collection.__table__,
        ConversationSession.__table__,
        ConversationMessage.__table__,
        ConversationSummary.__table__,
    ):
        tbl.create(engine, checkfirst=True)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def test_inv09_complete_qa_pairs_keeps_newest_over_1000_messages() -> None:
    db = _sqlite_session()
    sid, uid, cid = uuid4(), uuid4(), uuid4()
    db.add(ConversationSession(id=sid, user_id=uid, collection_id=cid, session_name="long"))
    db.commit()
    t0 = datetime(2026, 1, 1, 0, 0, 0)
    msgs = []
    for i in range(505):
        msgs.append(
            ConversationMessage(
                id=uuid4(),
                session_id=sid,
                content=f"Q-{i}",
                role="user",
                message_type="question",
                created_at=t0 + timedelta(seconds=2 * i),
            )
        )
        msgs.append(
            ConversationMessage(
                id=uuid4(),
                session_id=sid,
                content=f"A-{i}",
                role="assistant",
                message_type="answer",
                created_at=t0 + timedelta(seconds=2 * i + 1),
            )
        )
    db.bulk_save_objects(msgs)
    db.commit()

    repo = ConversationRepository(db)
    pairs = repo.complete_qa_pairs_newest_first(sid)
    assert pairs[0].user == "Q-504"
    assert pairs[0].assistant == "A-504"
    assert all(p.user != "Q-0" for p in pairs)
    db.close()
