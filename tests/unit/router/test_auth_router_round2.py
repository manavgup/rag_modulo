"""Auth routes report session state and reject invalid credentials."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

from core.config import get_settings
from rag_solution.router.auth_router import router

pytestmark = pytest.mark.unit


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-secret-key-for-ci")

    @app.middleware("http")
    async def inject_user(request, call_next):
        user_uuid = request.headers.get("X-Test-User-Id")
        request.state.user = (
            {"uuid": user_uuid, "id": user_uuid, "email": "owner@example.com", "name": "Owner", "role": "user"}
            if user_uuid
            else {}
        )
        return await call_next(request)

    app.include_router(router)
    return TestClient(app)


def test_check_auth_and_session_reject_missing_or_invalid_tokens(client: TestClient) -> None:
    settings = get_settings()
    missing = client.get("/api/auth/check-auth")
    assert missing.status_code == 200
    assert missing.json()["authenticated"] is False

    bad_scheme = client.get("/api/auth/check-auth", headers={"Authorization": "Basic abc"})
    assert bad_scheme.json()["authenticated"] is False

    invalid = client.get("/api/auth/check-auth", headers={"Authorization": "Bearer not-a-token"})
    assert invalid.json()["authenticated"] is False

    token = jwt.encode(
        {"sub": "user-1", "exp": datetime.now(UTC) + timedelta(minutes=5)},
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    valid = client.get("/api/auth/check-auth", headers={"Authorization": f"Bearer {token}"})
    assert valid.json()["authenticated"] is True
    assert valid.json()["user_id"] == "user-1"

    expired = jwt.encode(
        {"sub": "user-1", "exp": datetime.now(UTC) - timedelta(minutes=5)},
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    expired_response = client.get("/api/auth/check-auth", headers={"Authorization": f"Bearer {expired}"})
    assert expired_response.json()["authenticated"] is False

    session = client.get("/api/auth/session")
    assert session.status_code == 200
    assert session.json()["authenticated"] is False


def test_current_user_logout_and_deprecated_cli_token(client: TestClient) -> None:
    unauthenticated = client.get("/api/auth/me")
    assert unauthenticated.status_code == 401

    current = client.get("/api/auth/me", headers={"X-Test-User-Id": "owner-1"})
    assert current.status_code == 200, current.text
    assert current.json()["uuid"] == "owner-1"

    logged_out = client.post("/api/auth/logout")
    assert logged_out.status_code == 200
    assert logged_out.json()["message"] == "Logged out successfully"

    deprecated = client.post("/api/auth/cli/token", json={"code": "abc", "state": "xyz"})
    assert deprecated.status_code in {410, 422}

    started = client.post("/api/auth/cli/start", json={"provider": "ibm", "callback_port": 8080})
    assert started.status_code == 200, started.text
    assert "auth_url" in started.json()

    rejected = client.post("/api/auth/cli/start", json={"provider": "other"})
    assert rejected.status_code == 400

    polled = client.post("/api/auth/device/poll", json={"device_code": "missing-code"})
    assert polled.status_code == 200
    assert polled.json()["status"] == "error"

    rejected_device = client.post("/api/auth/device/start", json={"provider": "other"})
    assert rejected_device.status_code == 400

    settings = get_settings()
    token = jwt.encode(
        {
            "sub": "user-1",
            "name": "Owner",
            "email": "owner@example.com",
            "uuid": "owner-1",
            "role": "user",
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    session = client.get("/api/auth/session", headers={"Authorization": f"Bearer {token}"})
    assert session.status_code == 200
    assert session.json()["authenticated"] is True
    assert session.json()["user"]["email"] == "owner@example.com"

    userinfo = client.get("/api/auth/userinfo", headers={"Authorization": f"Bearer {token}"})
    assert userinfo.status_code == 200, userinfo.text
    assert userinfo.json()["email"]

    missing_discovery = client.get("/api/auth/oidc-config")
    assert missing_discovery.status_code == 500
    missing_token_url = client.post("/api/auth/token", data={"code": "unused"})
    assert missing_token_url.status_code == 500
    quiet = TestClient(client.app, raise_server_exceptions=False)
    login = quiet.get("/api/auth/login")
    assert login.status_code in {302, 500}
    callback = quiet.get("/api/auth/callback")
    assert callback.status_code in {302, 500}


def test_userinfo_reads_a_signed_token_when_bypass_is_off(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("rag_solution.router.auth_router.is_bypass_mode_active", lambda: False)
    settings = get_settings()
    token = jwt.encode(
        {
            "sub": "user-1",
            "name": "Owner",
            "email": "owner@example.com",
            "uuid": "owner-1",
            "role": "user",
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    userinfo = client.get("/api/auth/userinfo", headers={"Authorization": f"Bearer {token}"})
    assert userinfo.status_code == 200, userinfo.text
    assert userinfo.json()["email"] == "owner@example.com"
    missing = client.get("/api/auth/userinfo")
    assert missing.status_code == 401
    bad_scheme = client.get("/api/auth/userinfo", headers={"Authorization": "Basic abc"})
    assert bad_scheme.status_code == 401
    invalid = client.get("/api/auth/userinfo", headers={"Authorization": "Bearer not-a-token"})
    assert invalid.status_code == 401
