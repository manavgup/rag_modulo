"""Public behavior of request auth, ownership, and readiness dependencies."""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from core.config import Settings, get_settings
from rag_solution.core.dependencies import (
    AuthenticatedUser,
    get_collection_service,
    get_current_user,
    require_authenticated_user,
    require_collection_access_for_search,
    require_collection_ready,
    require_owned_session,
    verify_collection_access,
    verify_user_access,
)
from rag_solution.file_management.database import get_db
from rag_solution.models.collection import Collection
from rag_solution.models.conversation import ConversationSession
from rag_solution.models.file import File
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.team import Team
from rag_solution.models.user import User
from rag_solution.models.user_collection import UserCollection
from rag_solution.models.user_team import UserTeam
from rag_solution.schemas.collection_schema import CollectionStatus

pytestmark = pytest.mark.unit


def _sqlite_session() -> tuple[Session, object]:
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    engine.dialect.type_compiler_instance.visit_UUID = lambda _type, **_kw: "CHAR(32)"
    for table in (
        LLMProvider.__table__,
        LLMModel.__table__,
        User.__table__,
        Team.__table__,
        UserTeam.__table__,
        Collection.__table__,
        File.__table__,
        UserCollection.__table__,
        ConversationSession.__table__,
    ):
        table.create(engine, checkfirst=True)
    session = sessionmaker(bind=engine, autocommit=False, autoflush=False)()
    return session, engine


@pytest.fixture
def db() -> Iterator[Session]:
    session, engine = _sqlite_session()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _user(session: Session, *, role: str = "user") -> User:
    user = User(id=uuid4(), ibm_id=f"ibm-{uuid4()}", email=f"{uuid4().hex[:8]}@example.com", name="Owner", role=role)
    session.add(user)
    session.commit()
    return user


def _collection(session: Session, status: CollectionStatus = CollectionStatus.COMPLETED) -> Collection:
    collection = Collection(
        id=uuid4(),
        name="Docs",
        vector_db_name=f"docs_{uuid4().hex[:8]}",
        status=status,
        is_private=True,
    )
    session.add(collection)
    session.commit()
    return collection


def test_get_current_user_maps_uuid_and_requires_auth() -> None:
    request = SimpleNamespace(state=SimpleNamespace(user={"uuid": str(uuid4()), "email": "a@example.com"}))
    mapped = get_current_user(request, Settings(skip_auth=True))
    assert isinstance(mapped["user_id"], UUID)

    missing = SimpleNamespace(state=SimpleNamespace())
    with pytest.raises(HTTPException) as exc:
        get_current_user(missing, get_settings().model_copy(update={"skip_auth": False}))
    assert exc.value.status_code == 401


def test_get_current_user_skip_auth_fallback_uses_mock_identity() -> None:
    request = SimpleNamespace(state=SimpleNamespace())
    user = get_current_user(request, Settings(skip_auth=True, mock_user_email="dev@example.com"))
    assert user["email"] == "dev@example.com"
    assert user["role"] == "admin"
    assert user["uuid"]


def test_verify_user_access_allows_self_and_rejects_other_user(db: Session) -> None:
    owner = _user(db)
    request = SimpleNamespace(state=SimpleNamespace(user={"uuid": str(owner.id)}))
    settings = get_settings().model_copy(update={"skip_auth": False})
    result = verify_user_access(owner.id, request, db, settings)
    assert result.id == owner.id
    assert result.email == owner.email

    stranger = uuid4()
    other_request = SimpleNamespace(state=SimpleNamespace(user={"uuid": str(stranger)}))
    with pytest.raises(HTTPException) as exc:
        verify_user_access(owner.id, other_request, db, settings)
    assert exc.value.status_code == 403


def test_verify_user_access_missing_user_is_404(db: Session) -> None:
    missing_id = uuid4()
    request = SimpleNamespace(state=SimpleNamespace(user={"uuid": str(missing_id)}))
    with pytest.raises(HTTPException) as exc:
        verify_user_access(missing_id, request, db, get_settings().model_copy(update={"skip_auth": False}))
    assert exc.value.status_code == 404


def test_verify_collection_access_allows_member_and_rejects_others(db: Session) -> None:
    owner = _user(db)
    stranger = _user(db)
    collection = Collection(
        id=uuid4(),
        name="Access",
        vector_db_name="access_coll",
        status=CollectionStatus.COMPLETED,
        is_private=True,
    )
    db.add(collection)
    db.add(UserCollection(user_id=owner.id, collection_id=collection.id))
    db.commit()
    settings = get_settings().model_copy(update={"skip_auth": False})
    owner_request = SimpleNamespace(state=SimpleNamespace(user={"uuid": str(owner.id)}))
    assert verify_collection_access(collection.id, owner.id, owner_request, db, settings) is True

    stranger_request = SimpleNamespace(state=SimpleNamespace(user={"uuid": str(stranger.id)}))
    with pytest.raises(HTTPException) as denied:
        verify_collection_access(collection.id, stranger.id, stranger_request, db, settings)
    assert denied.value.status_code == 403

    missing_request = SimpleNamespace(state=SimpleNamespace(user={"uuid": str(owner.id)}))
    with pytest.raises(HTTPException) as missing:
        verify_collection_access(uuid4(), owner.id, missing_request, db, settings)
    assert missing.value.status_code == 403


@pytest.mark.parametrize(
    ("status", "detail_part"),
    [
        (CollectionStatus.PROCESSING, "still processing"),
        (CollectionStatus.CREATED, "no documents"),
        (CollectionStatus.ERROR, "encountered errors"),
    ],
)
def test_require_collection_ready_rejects_unready_status(status: CollectionStatus, detail_part: str) -> None:
    collection_id = uuid4()
    with pytest.raises(HTTPException) as exc:
        require_collection_ready(SimpleNamespace(status=status), collection_id)
    assert exc.value.status_code == 400
    assert detail_part in str(exc.value.detail)


def test_require_collection_ready_accepts_completed() -> None:
    require_collection_ready(SimpleNamespace(status=CollectionStatus.COMPLETED), uuid4())
    require_collection_ready(SimpleNamespace(status="completed"), uuid4())


def test_owned_session_and_search_access_http_gates(db: Session) -> None:
    owner = _user(db)
    stranger = _user(db)
    collection = _collection(db, CollectionStatus.COMPLETED)
    db.add(UserCollection(user_id=owner.id, collection_id=collection.id))
    session_row = ConversationSession(
        id=uuid4(),
        user_id=owner.id,
        collection_id=collection.id,
        session_name="Owner chat",
    )
    db.add(session_row)
    db.commit()

    app = FastAPI()

    @app.middleware("http")
    async def inject_user(request: Request, call_next):
        user_uuid = request.headers.get("X-Test-User-Id")
        request.state.user = {"uuid": user_uuid} if user_uuid else {}
        return await call_next(request)

    @app.get("/session/{session_id}")
    async def read_session(session: ConversationSession = Depends(require_owned_session)) -> dict[str, str]:
        return {"id": str(session.id)}

    @app.post("/search")
    async def search(collection_id: UUID = Depends(require_collection_access_for_search)) -> dict[str, str]:
        return {"collection_id": str(collection_id)}

    @app.get("/me")
    async def me(user: AuthenticatedUser = Depends(require_authenticated_user)) -> dict[str, str]:
        return {"user_id": str(user.user_id)}

    def override_db() -> Iterator[Session]:
        yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: get_settings().model_copy(update={"skip_auth": False})

    class _Collections:
        def get_collection(self, collection_id: UUID):
            row = db.get(Collection, collection_id)
            return row

        def user_can_query(self, user_id: UUID, collection_id: UUID) -> bool:
            return (
                db.query(UserCollection)
                .filter(UserCollection.user_id == user_id, UserCollection.collection_id == collection_id)
                .first()
                is not None
            )

    app.dependency_overrides[get_collection_service] = lambda: _Collections()

    with TestClient(app) as client:
        owner_headers = {"X-Test-User-Id": str(owner.id)}
        stranger_headers = {"X-Test-User-Id": str(stranger.id)}

        owned = client.get(f"/session/{session_row.id}", headers=owner_headers)
        assert owned.status_code == 200
        assert owned.json()["id"] == str(session_row.id)

        denied = client.get(f"/session/{session_row.id}", headers=stranger_headers)
        assert denied.status_code == 404

        missing = client.get(f"/session/{uuid4()}", headers=owner_headers)
        assert missing.status_code == 404

        allowed = client.post(
            "/search",
            headers=owner_headers,
            json={"question": "What is Atlas?", "collection_id": str(collection.id), "user_id": str(owner.id)},
        )
        assert allowed.status_code == 200

        forbidden = client.post(
            "/search",
            headers=stranger_headers,
            json={"question": "What is Atlas?", "collection_id": str(collection.id), "user_id": str(stranger.id)},
        )
        assert forbidden.status_code == 403

        unauthenticated = client.get("/me")
        assert unauthenticated.status_code == 401

        processing = _collection(db, CollectionStatus.PROCESSING)
        db.add(UserCollection(user_id=owner.id, collection_id=processing.id))
        db.commit()
        not_ready = client.post(
            "/search",
            headers=owner_headers,
            json={"question": "What is Atlas?", "collection_id": str(processing.id), "user_id": str(owner.id)},
        )
        assert not_ready.status_code == 400
        assert "still processing" in not_ready.json()["detail"]
