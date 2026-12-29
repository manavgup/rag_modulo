"""Regression tests for POST /api/conversations/{session_id}/messages."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag_solution.core.dependencies import (
    get_conversation_service,
    get_current_user,
    get_message_processing_orchestrator,
)
from rag_solution.router.conversation_router import router
from rag_solution.schemas.conversation_schema import (
    ConversationMessageOutput,
    ConversationSessionOutput,
    MessageRole,
    MessageType,
    SessionStatus,
)


@pytest.mark.unit
class TestConversationMessagesPostRoute:
    """Live conversation message route must use orchestrator processing with auth."""

    @pytest.fixture
    def session_id(self):
        return uuid4()

    @pytest.fixture
    def user_id(self):
        return uuid4()

    @pytest.fixture
    def mock_conversation_service(self):
        return Mock()

    @pytest.fixture
    def mock_orchestrator(self):
        orchestrator = Mock()
        orchestrator.process_user_message = AsyncMock()
        return orchestrator

    @pytest.fixture
    def app(self, mock_conversation_service, mock_orchestrator, user_id):
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_current_user] = lambda: {"uuid": str(user_id)}
        app.dependency_overrides[get_conversation_service] = lambda: mock_conversation_service
        app.dependency_overrides[get_message_processing_orchestrator] = lambda: mock_orchestrator
        return app

    @pytest.fixture
    def client(self, app):
        return TestClient(app)

    def test_post_messages_route_is_process_conversation_message_only(self):
        """Exactly one POST handler for session messages; it must be the orchestrator path."""
        post_handlers = [
            route
            for route in router.routes
            if getattr(route, "methods", None)
            and "POST" in route.methods
            and route.path.endswith("/{session_id}/messages")
        ]
        assert len(post_handlers) == 1
        assert post_handlers[0].endpoint.__name__ == "process_conversation_message"

    def test_post_messages_returns_403_when_user_does_not_own_session(
        self, client, mock_conversation_service, session_id, user_id
    ):
        mock_conversation_service.get_session = AsyncMock(return_value=None)

        response = client.post(
            f"/api/conversations/{session_id}/messages",
            json={
                "session_id": str(session_id),
                "content": "Hello",
                "role": MessageRole.USER.value,
                "message_type": MessageType.QUESTION.value,
            },
        )

        assert response.status_code == 403
        mock_conversation_service.get_session.assert_awaited_once_with(session_id, user_id)

    def test_post_messages_returns_201_and_calls_orchestrator(
        self,
        client,
        mock_conversation_service,
        mock_orchestrator,
        session_id,
        user_id,
    ):
        message_id = uuid4()
        session = ConversationSessionOutput(
            id=session_id,
            user_id=user_id,
            collection_id=uuid4(),
            session_name="Test",
            status=SessionStatus.ACTIVE,
            context_window_size=4096,
            max_messages=100,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
            message_count=0,
            is_archived=False,
        )
        assistant_message = ConversationMessageOutput(
            id=message_id,
            session_id=session_id,
            content="Answer",
            role=MessageRole.ASSISTANT,
            message_type=MessageType.ANSWER,
            created_at=datetime.now(UTC),
        )

        mock_conversation_service.get_session = AsyncMock(return_value=session)
        mock_orchestrator.process_user_message.return_value = assistant_message

        response = client.post(
            f"/api/conversations/{session_id}/messages",
            json={
                "session_id": str(session_id),
                "content": "What is RAG?",
                "role": MessageRole.USER.value,
                "message_type": MessageType.QUESTION.value,
            },
        )

        assert response.status_code == 201
        assert response.json()["content"] == "Answer"
        mock_orchestrator.process_user_message.assert_awaited_once()
