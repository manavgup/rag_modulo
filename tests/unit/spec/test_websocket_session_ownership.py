"""Behavioral acceptance: /ws chat_message enforces session ownership.

Real FastAPI /ws route and SQLite-backed ConversationRepository.
External model/retrieval are faked; ownership must fail closed before processing.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from rag_solution.core.dependencies import get_conversation_service
from rag_solution.file_management.database import get_db
from rag_solution.models import Base, Collection, ConversationMessage, ConversationSession, ConversationSummary, User
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.repository.conversation_repository import ConversationRepository
from rag_solution.router.websocket_router import router as websocket_router
from rag_solution.schemas.collection_schema import CollectionStatus
from rag_solution.schemas.conversation_schema import ConversationMessageOutput, MessageRole, MessageType
from rag_solution.services.conversation_service import ConversationService

from .behavioral_search import require_contract

pytestmark = pytest.mark.unit


def _token_for(user_id: UUID) -> str:
    return jwt.encode(
        {
            "sub": f"ibm-{user_id}",
            "email": f"{user_id}@example.test",
            "name": "Spec user",
            "uuid": str(user_id),
            "role": "user",
            "exp": datetime.now(UTC) + timedelta(hours=1),
        },
        key="unused",
        algorithm="HS256",
    )


@dataclass
class WsOwnershipHarness:
    client: TestClient
    db: Session
    owner_id: UUID
    other_id: UUID
    session_id: UUID
    collection_id: UUID
    process_user_message: AsyncMock

    def connect(self, user_id: UUID):
        return self.client.websocket_connect(f"/ws?token={_token_for(user_id)}")

    def rows(self) -> list[ConversationMessage]:
        self.db.expire_all()
        return list(self.db.scalars(select(ConversationMessage).order_by(ConversationMessage.created_at)))

    def chat_frames(self, user_id: UUID, session_id: UUID | str, content: str = "hello") -> list[dict]:
        with self.connect(user_id) as ws:
            welcome = json.loads(ws.receive_text())
            assert welcome["type"] == "connection_established"
            ws.send_text(
                json.dumps(
                    {
                        "type": "chat_message",
                        "session_id": str(session_id),
                        "content": content,
                    }
                )
            )
            frames: list[dict] = []
            # Owner success: processing + ai_response. Refusal: single error.
            # Cap reads so a buggy path cannot hang the test.
            for _ in range(3):
                try:
                    frames.append(json.loads(ws.receive_text()))
                except Exception:
                    break
                if frames[-1].get("type") in {"error", "ai_response"}:
                    break
            return frames


@pytest.fixture
def ws_ownership_harness(monkeypatch: pytest.MonkeyPatch) -> Iterator[WsOwnershipHarness]:
    # Unit-test CI sets SKIP_AUTH=true, which collapses every /ws connection to one mock user.
    # Keep JWT identities so owner vs non-owner is observable on the real route.
    monkeypatch.setenv("SKIP_AUTH", "false")

    engine = create_engine(
        "sqlite+pysqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(
        engine,
        tables=[
            model.__table__
            for model in (
                LLMProvider,
                LLMModel,
                User,
                Collection,
                ConversationSession,
                ConversationMessage,
                ConversationSummary,
            )
        ],
    )

    owner_id, other_id = uuid4(), uuid4()
    collection_id, session_id = uuid4(), uuid4()

    with Session(engine) as db:
        db.add_all(
            [
                User(id=owner_id, ibm_id="owner", email="owner@example.test", name="Owner"),
                User(id=other_id, ibm_id="other", email="other@example.test", name="Other"),
                Collection(
                    id=collection_id,
                    name="Owned collection",
                    vector_db_name="owned_fixture",
                    status=CollectionStatus.COMPLETED,
                    is_private=True,
                ),
                ConversationSession(
                    id=session_id,
                    user_id=owner_id,
                    collection_id=collection_id,
                    session_name="Owner session",
                ),
            ]
        )
        db.commit()

        settings = SimpleNamespace()
        repo = ConversationRepository(db)
        conversation = ConversationService(db, settings, repo, Mock())
        process_user_message = AsyncMock(
            return_value=ConversationMessageOutput(
                id=uuid4(),
                session_id=session_id,
                content="fixture reply",
                role=MessageRole.ASSISTANT,
                message_type=MessageType.ANSWER,
                created_at=datetime.now(UTC),
                token_count=3,
                metadata=None,
            )
        )
        conversation.process_user_message = process_user_message  # type: ignore[method-assign]

        app = FastAPI()
        app.include_router(websocket_router)

        def _override_db():
            yield db

        app.dependency_overrides[get_db] = _override_db
        app.dependency_overrides[get_conversation_service] = lambda: conversation

        with TestClient(app) as client:
            yield WsOwnershipHarness(
                client=client,
                db=db,
                owner_id=owner_id,
                other_id=other_id,
                session_id=session_id,
                collection_id=collection_id,
                process_user_message=process_user_message,
            )

    engine.dispose()


class TestWebsocketSessionOwnership:
    def test_non_owner_is_refused_before_processing(self, ws_ownership_harness: WsOwnershipHarness) -> None:
        h = ws_ownership_harness
        frames = h.chat_frames(h.other_id, h.session_id)

        require_contract(
            frames
            and frames[0].get("type") == "error"
            and all(frame.get("type") != "processing" for frame in frames)
            and h.process_user_message.await_count == 0
            and not h.rows(),
            f"non-owner frames={frames}; process_calls={h.process_user_message.await_count}; rows={len(h.rows())}",
        )

    def test_unknown_session_gets_same_refusal(self, ws_ownership_harness: WsOwnershipHarness) -> None:
        h = ws_ownership_harness
        unknown = uuid4()
        frames = h.chat_frames(h.owner_id, unknown)

        require_contract(
            frames
            and frames[0].get("type") == "error"
            and all(frame.get("type") != "processing" for frame in frames)
            and h.process_user_message.await_count == 0
            and not h.rows(),
            f"unknown-session frames={frames}; process_calls={h.process_user_message.await_count}; rows={len(h.rows())}",
        )

    def test_owner_chat_still_processes(self, ws_ownership_harness: WsOwnershipHarness) -> None:
        h = ws_ownership_harness
        frames = h.chat_frames(h.owner_id, h.session_id, content="owner question")

        require_contract(
            any(frame.get("type") == "processing" for frame in frames)
            and any(frame.get("type") == "ai_response" for frame in frames)
            and h.process_user_message.await_count == 1,
            f"owner frames={frames}; process_calls={h.process_user_message.await_count}",
        )
        called_with = h.process_user_message.await_args.args[0]
        assert str(called_with.session_id) == str(h.session_id)
        assert called_with.content == "owner question"
