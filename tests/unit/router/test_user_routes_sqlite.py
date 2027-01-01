"""User HTTP routes enforce self-access and persist profile changes."""

from __future__ import annotations

from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from core.config import get_settings
from rag_solution.file_management.database import get_db
from rag_solution.models.collection import Collection
from rag_solution.models.file import File
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.team import Team
from rag_solution.models.user import User
from rag_solution.models.user_collection import UserCollection
from rag_solution.models.user_team import UserTeam
from rag_solution.router.user_router import router
from rag_solution.schemas.collection_schema import CollectionStatus

pytestmark = pytest.mark.unit


@pytest.fixture
def api() -> Iterator[tuple[TestClient, Session, User, User, Collection]]:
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
    ):
        table.create(engine, checkfirst=True)
    db = sessionmaker(bind=engine, autocommit=False, autoflush=False)()
    owner = User(id=uuid4(), ibm_id="owner", email="owner@example.com", name="Owner", role="user")
    stranger = User(id=uuid4(), ibm_id="stranger", email="stranger@example.com", name="Stranger", role="user")
    collection = Collection(
        id=uuid4(),
        name="Owned",
        vector_db_name="owned_coll",
        status=CollectionStatus.COMPLETED,
        is_private=True,
    )
    db.add_all([owner, stranger, collection, UserCollection(user_id=owner.id, collection_id=collection.id)])
    db.commit()

    app = FastAPI()

    @app.middleware("http")
    async def inject_user(request: Request, call_next):
        user_uuid = request.headers.get("X-Test-User-Id")
        request.state.user = {"uuid": user_uuid, "role": "user"} if user_uuid else {}
        return await call_next(request)

    app.include_router(router)

    def override_db() -> Iterator[Session]:
        yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: get_settings().model_copy(update={"skip_auth": False})
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, db, owner, stranger, collection
    db.close()
    engine.dispose()


@pytest.mark.xfail(strict=True, reason="bug: #1079")
def test_get_user_returns_owner_profile(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, owner, _stranger, _collection = api
    response = client.get(f"/api/users/{owner.id}", headers={"X-Test-User-Id": str(owner.id)})
    assert response.status_code == 200
    assert response.json()["email"] == "owner@example.com"


def test_get_user_rejects_other_user(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, owner, stranger, _collection = api
    response = client.get(f"/api/users/{owner.id}", headers={"X-Test-User-Id": str(stranger.id)})
    assert response.status_code == 403
    assert "email" not in response.json()


@pytest.mark.xfail(strict=True, reason="bug: #1079")
def test_get_user_requires_authentication(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, owner, _stranger, _collection = api
    response = client.get(f"/api/users/{owner.id}")
    assert response.status_code == 401


@pytest.mark.xfail(strict=True, reason="bug: #1079")
def test_update_user_persists_owner_change(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, db, owner, stranger, _collection = api
    updated = client.put(
        f"/api/users/{owner.id}",
        headers={"X-Test-User-Id": str(owner.id)},
        json={"ibm_id": "owner", "email": "owner@example.com", "name": "Owner Renamed", "role": "user"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Owner Renamed"
    stored = db.get(User, owner.id)
    assert stored is not None
    assert stored.name == "Owner Renamed"
    denied = client.put(
        f"/api/users/{owner.id}",
        headers={"X-Test-User-Id": str(stranger.id)},
        json={"ibm_id": "owner", "email": "owner@example.com", "name": "Hijack", "role": "user"},
    )
    assert denied.status_code == 403


def test_user_collections_are_self_only(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, owner, stranger, collection = api
    owned = client.get(f"/api/users/{owner.id}/collections", headers={"X-Test-User-Id": str(owner.id)})
    assert owned.status_code == 200
    assert [row["id"] for row in owned.json()] == [str(collection.id)]

    denied = client.get(f"/api/users/{owner.id}/collections", headers={"X-Test-User-Id": str(stranger.id)})
    assert denied.status_code == 403

    removed = client.delete(
        f"/api/users/{owner.id}/collections/{collection.id}",
        headers={"X-Test-User-Id": str(owner.id)},
    )
    assert removed.status_code == 200
    remaining = client.get(f"/api/users/{owner.id}/collections", headers={"X-Test-User-Id": str(owner.id)})
    assert remaining.status_code == 200
    assert remaining.json() == []


@pytest.mark.xfail(strict=True, reason="bug: #1087")
def test_get_missing_user_is_404(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, owner, _stranger, _collection = api
    response = client.get(f"/api/users/{uuid4()}", headers={"X-Test-User-Id": str(owner.id)})
    assert response.status_code == 404


@pytest.mark.xfail(strict=True, reason="bug: #1086")
def test_remove_missing_collection_membership_is_404(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, owner, _stranger, collection = api
    response = client.delete(
        f"/api/users/{owner.id}/collections/{uuid4()}",
        headers={"X-Test-User-Id": str(owner.id)},
    )
    assert response.status_code == 404
    remaining = client.get(f"/api/users/{owner.id}/collections", headers={"X-Test-User-Id": str(owner.id)})
    assert remaining.status_code == 200
    assert [row["id"] for row in remaining.json()] == [str(collection.id)]


def test_remove_missing_membership_does_not_succeed(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, owner, _stranger, collection = api
    response = client.delete(
        f"/api/users/{owner.id}/collections/{uuid4()}",
        headers={"X-Test-User-Id": str(owner.id)},
    )
    assert response.status_code != 200
    remaining = client.get(f"/api/users/{owner.id}/collections", headers={"X-Test-User-Id": str(owner.id)})
    assert [row["id"] for row in remaining.json()] == [str(collection.id)]


def test_get_user_rejects_invalid_id(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, owner, _stranger, _collection = api
    response = client.get("/api/users/not-a-uuid", headers={"X-Test-User-Id": str(owner.id)})
    assert response.status_code == 422


@pytest.mark.xfail(strict=True, reason="bug: #1083")
def test_user_collections_require_authentication(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, owner, _stranger, _collection = api
    missing_auth = client.get(f"/api/users/{owner.id}/collections")
    assert missing_auth.status_code == 401
