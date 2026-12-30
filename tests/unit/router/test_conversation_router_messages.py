"""Regression tests for POST /api/conversations/{session_id}/messages."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from rag_solution.core.dependencies import (
    AuthenticatedUser,
    get_collection_service,
    get_conversation_repository,
    get_current_user,
    get_db,
    get_search_pipeline,
    require_authenticated_user,
    require_owned_session,
)
from rag_solution.models.collection import Collection
from rag_solution.models.conversation import ConversationSession
from rag_solution.models.file import File
from rag_solution.models.user import User
from rag_solution.models.user_collection import UserCollection
from rag_solution.repository.collection_repository import CollectionRepository
from rag_solution.repository.conversation_repository import ConversationRepository
from rag_solution.router.conversation_router import router
from rag_solution.schemas.collection_schema import CollectionStatus
from rag_solution.schemas.conversation_schema import (
    ConversationMessageOutput,
    MessageRole,
    MessageType,
)
from rag_solution.search.response_schema import SearchResponse
from rag_solution.services.collection_service import CollectionService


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
        app.dependency_overrides[get_collection_service] = lambda: Mock(
            get_collection=Mock(return_value=Mock(id=mock_session.collection_id, status=CollectionStatus.COMPLETED)),
            user_can_query=Mock(return_value=True),
        )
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

    def test_post_messages_returns_404_when_user_does_not_own_session(self, mock_pipeline):
        """Real require_owned_session loads the session row and rejects a non-owner."""
        engine = create_engine(
            "sqlite+pysqlite://",
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
        for table in (
            User.__table__,
            Collection.__table__,
            UserCollection.__table__,
            File.__table__,
            ConversationSession.__table__,
        ):
            table.create(engine, checkfirst=True)

        owner_id, other_id, collection_id, session_id = uuid4(), uuid4(), uuid4(), uuid4()
        session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        db = session_factory()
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
                UserCollection(user_id=owner_id, collection_id=collection_id),
                ConversationSession(
                    id=session_id,
                    user_id=owner_id,
                    collection_id=collection_id,
                    session_name="Owner session",
                ),
            ]
        )
        db.commit()

        collection_service = CollectionService.__new__(CollectionService)
        collection_service.db = db
        collection_service.collection_repository = CollectionRepository(db)
        repo = ConversationRepository(db)

        app = FastAPI()
        app.include_router(router)

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = lambda: {"uuid": str(other_id)}
        app.dependency_overrides[require_authenticated_user] = lambda: AuthenticatedUser(user_id=other_id)
        app.dependency_overrides[get_collection_service] = lambda: collection_service
        app.dependency_overrides[get_search_pipeline] = lambda: mock_pipeline
        app.dependency_overrides[get_conversation_repository] = lambda: repo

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
        assert response.status_code == 404
        mock_pipeline.run.assert_not_called()
        db.close()
        engine.dispose()
