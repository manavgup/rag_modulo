"""Regression tests for POST /api/conversations/{session_id}/messages."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException, status
from fastapi.testclient import TestClient

from rag_solution.core.dependencies import (
    AuthenticatedUser,
    get_conversation_repository,
    get_current_user,
    get_db,
    get_search_pipeline,
    require_authenticated_user,
    require_owned_session,
)
from rag_solution.router.conversation_router import router
from rag_solution.schemas.conversation_schema import (
    ConversationMessageOutput,
    MessageRole,
    MessageType,
)
from rag_solution.search.response_schema import SearchResponse


@pytest.mark.unit
class TestConversationMessagesPostRoute:
    """Thin chat route must call SearchPipeline and save_turn."""

    @pytest.fixture
    def session_id(self):
        return uuid4()

    @pytest.fixture
    def user_id(self):
        return uuid4()

    @pytest.fixture
    def mock_session(self, session_id, user_id):
        session = Mock()
        session.id = session_id
        session.user_id = user_id
        session.collection_id = uuid4()
        return session

    @pytest.fixture
    def mock_pipeline(self):
        pipeline = Mock()
        pipeline.settings = Mock(spec=["search_model_profile", "max_context_length"])
        pipeline.settings.search_model_profile = "local_fixture"
        pipeline.settings.max_context_length = 1024
        pipeline.run = AsyncMock(
            return_value=SearchResponse(answer="Answer", sources=[], chunk_provenance=[], execution_time=0.1)
        )
        return pipeline

    @pytest.fixture
    def mock_repo(self):
        repo = Mock()
        repo.complete_qa_pairs_newest_first = Mock(return_value=[])
        msg_id = uuid4()
        repo.save_turn = Mock(
            return_value=ConversationMessageOutput(
                id=msg_id,
                session_id=uuid4(),
                content="Answer",
                role=MessageRole.ASSISTANT,
                message_type=MessageType.ANSWER,
                created_at=datetime.now(UTC),
            )
        )
        return repo

    @pytest.fixture
    def app(self, mock_session, mock_pipeline, mock_repo, user_id):
        app = FastAPI()
        app.include_router(router)
        mock_db = Mock()
        mock_db.expire_all = Mock()
        mock_db.rollback = Mock()

        app.dependency_overrides[get_current_user] = lambda: {"uuid": str(user_id)}
        app.dependency_overrides[require_authenticated_user] = lambda: AuthenticatedUser(user_id=user_id)
        app.dependency_overrides[require_owned_session] = lambda: mock_session
        app.dependency_overrides[get_search_pipeline] = lambda: mock_pipeline
        app.dependency_overrides[get_conversation_repository] = lambda: mock_repo
        app.dependency_overrides[get_db] = lambda: mock_db
        return app

    @pytest.fixture
    def client(self, app):
        return TestClient(app)

    def test_post_messages_route_is_process_conversation_message_only(self):
        post_handlers = [
            route
            for route in router.routes
            if getattr(route, "methods", None)
            and "POST" in route.methods
            and route.path.endswith("/{session_id}/messages")
        ]
        assert len(post_handlers) == 1
        assert post_handlers[0].endpoint.__name__ == "process_conversation_message"

    def test_post_messages_returns_201_and_calls_pipeline(self, client, mock_pipeline, mock_repo, session_id):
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
        mock_pipeline.run.assert_awaited_once()
        mock_repo.save_turn.assert_called_once()

    def test_post_messages_returns_404_when_user_does_not_own_session(
        self, session_id, user_id, mock_pipeline, mock_repo
    ):
        app = FastAPI()
        app.include_router(router)
        mock_db = Mock()
        mock_db.rollback = Mock()

        async def deny_owned_session():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

        app.dependency_overrides[get_current_user] = lambda: {"uuid": str(user_id)}
        app.dependency_overrides[require_authenticated_user] = lambda: AuthenticatedUser(user_id=user_id)
        app.dependency_overrides[require_owned_session] = deny_owned_session
        app.dependency_overrides[get_search_pipeline] = lambda: mock_pipeline
        app.dependency_overrides[get_conversation_repository] = lambda: mock_repo
        app.dependency_overrides[get_db] = lambda: mock_db

        client = TestClient(app)
        response = client.post(
            f"/api/conversations/{session_id}/messages",
            json={
                "session_id": str(session_id),
                "content": "What is RAG?",
                "role": MessageRole.USER.value,
                "message_type": MessageType.QUESTION.value,
            },
        )
        assert response.status_code in (403, 404)
        mock_pipeline.run.assert_not_called()
        mock_repo.save_turn.assert_not_called()