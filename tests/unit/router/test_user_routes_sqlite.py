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
    with TestClient(app) as client:
        yield client, db, owner, stranger, collection
    db.close()
    engine.dispose()


def test_user_base_routes_require_request_injection(api: tuple[TestClient, Session, User, User, Collection]) -> None:
    client, _db, owner, _stranger, _collection = api
    with pytest.raises(KeyError, match="request"):
        client.get(f"/api/users/{owner.id}", headers={"X-Test-User-Id": str(owner.id)})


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
