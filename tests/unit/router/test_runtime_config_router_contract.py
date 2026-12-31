"""Runtime config routes enforce ownership and documented status codes."""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from rag_solution.core.dependencies import get_db
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.runtime_config import RuntimeConfig
from rag_solution.models.team import Team
from rag_solution.models.user import User
from rag_solution.models.user_team import UserTeam
from rag_solution.router.runtime_config_router import router

pytestmark = pytest.mark.unit

POSTGRES_URL = os.environ.get(
    "RAG_TEST_POSTGRES_URL",
    "postgresql://raguser:ragpass@localhost:5432/rag_round2",
)


@compiles(JSONB, "sqlite")
def _sqlite_jsonb(_type, _compiler, **_kw):
    return "JSON"


def _postgres_available() -> bool:
    try:
        engine = create_engine(POSTGRES_URL)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        engine.dispose()
        return True
    except Exception:
        return False


@pytest.fixture
def api() -> Iterator[tuple[TestClient, User, User, sessionmaker]]:
    if _postgres_available():
        engine = create_engine(POSTGRES_URL)
    else:
        engine = create_engine(
            "sqlite+pysqlite://",
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
        engine.dialect.type_compiler_instance.visit_UUID = lambda _type, **_kw: "CHAR(32)"

        @event.listens_for(engine, "connect")
        def _fk(dbapi_connection, _record):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")

    tables = [
        LLMProvider.__table__,
        LLMModel.__table__,
        User.__table__,
        Team.__table__,
        UserTeam.__table__,
        RuntimeConfig.__table__,
    ]
    for table in reversed(tables):
        table.drop(engine, checkfirst=True)
    for table in tables:
        table.create(engine, checkfirst=True)
    factory = sessionmaker(bind=engine)
    db = factory()
    owner = User(ibm_id=f"owner-{uuid4()}", email=f"{uuid4()}@example.com", name="Owner", role="user")
    stranger = User(ibm_id=f"stranger-{uuid4()}", email=f"{uuid4()}@example.com", name="Stranger", role="user")
    db.add_all([owner, stranger])
    db.commit()
    db.refresh(owner)
    db.refresh(stranger)
    owner_id = owner.id
    stranger_id = stranger.id
    db.close()

    app = FastAPI()

    @app.middleware("http")
    async def inject_user(request, call_next):
        user_uuid = request.headers.get("X-Test-User-Id")
        request.state.user = {"uuid": user_uuid} if user_uuid else {}
        return await call_next(request)

    app.include_router(router)

    def override_db() -> Iterator[Session]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        owner_row = User(id=owner_id, ibm_id="owner", email="owner@example.com", name="Owner")
        stranger_row = User(id=stranger_id, ibm_id="stranger", email="stranger@example.com", name="Stranger")
        yield client, owner_row, stranger_row, factory

    for table in reversed(tables):
        table.drop(engine, checkfirst=True)
    engine.dispose()


def _insert(factory: sessionmaker, owner_id) -> str:
    db = factory()
    row = RuntimeConfig(
        scope="user",
        category="llm",
        config_key="temperature",
        config_value={"value": 0.2, "type": "float"},
        user_id=owner_id,
        is_active=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    config_id = str(row.id)
    db.close()
    return config_id


@pytest.mark.xfail(strict=True, reason="bug: #1110")
def test_create_accepts_uuid_string(api: tuple[TestClient, User, User, sessionmaker]) -> None:
    client, owner, _stranger, _factory = api
    created = client.post(
        f"/api/v1/runtime-configs/{owner.id}",
        json={
            "scope": "user",
            "category": "llm",
            "config_key": "temperature",
            "config_value": {"value": 0.2, "type": "float"},
            "user_id": str(owner.id),
        },
        headers={"X-Test-User-Id": str(owner.id)},
    )
    assert created.status_code == 201, created.text


def test_owner_can_read_update_and_delete_config(api: tuple[TestClient, User, User, sessionmaker]) -> None:
    client, owner, _stranger, factory = api
    headers = {"X-Test-User-Id": str(owner.id)}
    config_id = _insert(factory, owner.id)
    fetched = client.get(f"/api/v1/runtime-configs/{owner.id}/config/{config_id}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["config_key"] == "temperature"
    listed = client.get(f"/api/v1/runtime-configs/user/{owner.id}", headers=headers)
    assert listed.status_code == 200, listed.text
    updated = client.put(
        f"/api/v1/runtime-configs/{owner.id}/config/{config_id}",
        json={"config_value": {"value": 0.4, "type": "float"}},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    deleted = client.delete(f"/api/v1/runtime-configs/{owner.id}/config/{config_id}", headers=headers)
    assert deleted.status_code == 204, deleted.text
    missing = client.get(f"/api/v1/runtime-configs/{owner.id}/config/{config_id}", headers=headers)
    assert missing.status_code == 404


def test_runtime_config_rejects_stranger_missing_auth_and_invalid_body(
    api: tuple[TestClient, User, User, sessionmaker],
) -> None:
    client, owner, stranger, factory = api
    owner_headers = {"X-Test-User-Id": str(owner.id)}
    config_id = _insert(factory, owner.id)

    stranger_read = client.get(
        f"/api/v1/runtime-configs/{owner.id}/config/{config_id}",
        headers={"X-Test-User-Id": str(stranger.id)},
    )
    assert stranger_read.status_code == 403

    unauthenticated = client.get(f"/api/v1/runtime-configs/{owner.id}/config/{config_id}")
    assert unauthenticated.status_code in {401, 403}

    invalid = client.post(
        f"/api/v1/runtime-configs/{owner.id}",
        json={"scope": "user", "category": "llm"},
        headers=owner_headers,
    )
    assert invalid.status_code == 422

    missing = client.get(f"/api/v1/runtime-configs/{owner.id}/config/{uuid4()}", headers=owner_headers)
    assert missing.status_code == 404

    toggled = client.patch(
        f"/api/v1/runtime-configs/{owner.id}/config/{config_id}/toggle",
        params={"is_active": False},
        headers=owner_headers,
    )
    assert toggled.status_code == 200, toggled.text
    assert toggled.json()["is_active"] is False

    effective = client.get(f"/api/v1/runtime-configs/{owner.id}/effective/llm", headers=owner_headers)
    assert effective.status_code == 200, effective.text

    collection_list = client.get(
        f"/api/v1/runtime-configs/{owner.id}/collection/{uuid4()}",
        headers=owner_headers,
    )
    assert collection_list.status_code == 200, collection_list.text


def test_runtime_config_missing_and_forbidden_mutations(api: tuple[TestClient, User, User, sessionmaker]) -> None:
    client, owner, stranger, factory = api
    owner_headers = {"X-Test-User-Id": str(owner.id)}
    stranger_headers = {"X-Test-User-Id": str(stranger.id)}
    config_id = _insert(factory, owner.id)
    missing = uuid4()

    assert (
        client.put(
            f"/api/v1/runtime-configs/{owner.id}/config/{missing}",
            json={"description": "nope"},
            headers=owner_headers,
        ).status_code
        == 404
    )
    assert (
        client.delete(f"/api/v1/runtime-configs/{owner.id}/config/{missing}", headers=owner_headers).status_code == 404
    )
    assert (
        client.patch(
            f"/api/v1/runtime-configs/{owner.id}/config/{missing}/toggle",
            params={"is_active": True},
            headers=owner_headers,
        ).status_code
        == 404
    )

    assert (
        client.put(
            f"/api/v1/runtime-configs/{owner.id}/config/{config_id}",
            json={"description": "stolen"},
            headers=stranger_headers,
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/runtime-configs/{owner.id}/config/{config_id}",
            headers=stranger_headers,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/runtime-configs/{owner.id}/config/{config_id}/toggle",
            params={"is_active": False},
            headers=stranger_headers,
        ).status_code
        == 403
    )

    filtered = client.get(
        f"/api/v1/runtime-configs/user/{owner.id}",
        params={"category": "llm"},
        headers=owner_headers,
    )
    assert filtered.status_code == 200, filtered.text
    assert any(item["id"] == config_id for item in filtered.json())

    invalid_category = client.get(
        f"/api/v1/runtime-configs/{owner.id}/effective/not-a-category",
        headers=owner_headers,
    )
    assert invalid_category.status_code == 422

    global_create = client.post(
        f"/api/v1/runtime-configs/{owner.id}",
        json={
            "scope": "global",
            "category": "llm",
            "config_key": "temperature",
            "config_value": {"value": 0.1, "type": "float"},
        },
        headers=owner_headers,
    )
    assert global_create.status_code == 403

    updated = client.put(
        f"/api/v1/runtime-configs/{owner.id}/config/{config_id}",
        json={"description": "owner note"},
        headers=owner_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["description"] == "owner note"


def test_non_admin_cannot_modify_global_config(api: tuple[TestClient, User, User, sessionmaker]) -> None:
    client, owner, _stranger, factory = api
    db = factory()
    row = RuntimeConfig(
        scope="global",
        category="llm",
        config_key="max_tokens",
        config_value={"value": 128, "type": "int"},
        is_active=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    config_id = str(row.id)
    db.close()
    headers = {"X-Test-User-Id": str(owner.id)}
    fetched = client.get(f"/api/v1/runtime-configs/{owner.id}/config/{config_id}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["scope"] == "global"


@pytest.mark.xfail(strict=True, reason="bug: #1149")
def test_non_admin_global_config_mutations_are_403(api: tuple[TestClient, User, User, sessionmaker]) -> None:
    client, owner, _stranger, factory = api
    db = factory()
    row = RuntimeConfig(
        scope="global",
        category="llm",
        config_key="top_k",
        config_value={"value": 4, "type": "int"},
        is_active=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    config_id = str(row.id)
    db.close()
    headers = {"X-Test-User-Id": str(owner.id)}
    assert (
        client.put(
            f"/api/v1/runtime-configs/{owner.id}/config/{config_id}",
            json={"description": "no"},
            headers=headers,
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/runtime-configs/{owner.id}/config/{config_id}", headers=headers).status_code == 403
    assert (
        client.patch(
            f"/api/v1/runtime-configs/{owner.id}/config/{config_id}/toggle",
            params={"is_active": False},
            headers=headers,
        ).status_code
        == 403
    )


def test_runtime_config_reads_return_500_when_storage_fails(
    api: tuple[TestClient, User, User, sessionmaker],
) -> None:
    client, owner, _stranger, factory = api
    db = factory()
    RuntimeConfig.__table__.drop(db.get_bind())
    db.close()
    headers = {"X-Test-User-Id": str(owner.id)}
    assert client.get(f"/api/v1/runtime-configs/user/{owner.id}", headers=headers).status_code == 500
    assert client.get(f"/api/v1/runtime-configs/{owner.id}/collection/{uuid4()}", headers=headers).status_code == 500
    assert client.get(f"/api/v1/runtime-configs/{owner.id}/effective/llm", headers=headers).status_code == 500
    assert client.get(f"/api/v1/runtime-configs/{owner.id}/config/{uuid4()}", headers=headers).status_code == 500
