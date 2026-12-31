"""Auth router public HTTP behavior for token checks and CLI deprecation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from core.config import get_settings
from rag_solution.router.auth_router import router

pytestmark = pytest.mark.unit


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()

    @app.middleware("http")
    async def inject_user(request: Request, call_next):
        user_uuid = request.headers.get("X-Test-User-Id")
        if user_uuid:
            request.state.user = {
                "id": "ibm-user",
                "uuid": user_uuid,
                "email": "user@example.com",
                "name": "Auth User",
                "role": "user",
            }
        return await call_next(request)

    app.include_router(router)
    return TestClient(app)


def _token(**claims: object) -> str:
    settings = get_settings()
    payload = {
        "sub": "ibm-user",
        "email": "user@example.com",
        "name": "Auth User",
        "uuid": str(uuid4()),
        "role": "user",
        "exp": datetime.now(UTC) + timedelta(hours=1),
    }
    payload.update(claims)
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def test_check_auth_and_session_require_valid_bearer(client: TestClient) -> None:
    missing = client.get("/api/auth/check-auth")
    assert missing.status_code == 200
    assert missing.json() == {"authenticated": False}

    bad_scheme = client.get("/api/auth/check-auth", headers={"Authorization": "Basic abc"})
    assert bad_scheme.json()["authenticated"] is False

    invalid = client.get("/api/auth/check-auth", headers={"Authorization": "Bearer not-a-jwt"})
    assert invalid.json()["authenticated"] is False
    assert invalid.json()["error"] == "Invalid token"

    token = _token()
    ok = client.get("/api/auth/check-auth", headers={"Authorization": f"Bearer {token}"})
    assert ok.json()["authenticated"] is True
    assert ok.json()["user_id"] == "ibm-user"

    session = client.get("/api/auth/session", headers={"Authorization": f"Bearer {token}"})
    assert session.json()["authenticated"] is True
    assert session.json()["user"]["email"] == "user@example.com"

    missing_session = client.get("/api/auth/session")
    assert missing_session.status_code == 200
    assert missing_session.json()["authenticated"] is False

    expired = jwt.encode(
        {"sub": "ibm-user", "exp": datetime.now(UTC) - timedelta(minutes=1)},
        get_settings().jwt_secret_key,
        algorithm=get_settings().jwt_algorithm,
    )
    expired_resp = client.get("/api/auth/check-auth", headers={"Authorization": f"Bearer {expired}"})
    assert expired_resp.json()["authenticated"] is False
    assert expired_resp.json()["error"] == "Token expired"


def test_me_returns_request_user_or_401(client: TestClient) -> None:
    unauthenticated = client.get("/api/auth/me")
    assert unauthenticated.status_code == 401

    user_id = str(uuid4())
    authenticated = client.get("/api/auth/me", headers={"X-Test-User-Id": user_id})
    assert authenticated.status_code == 200
    assert authenticated.json()["uuid"] == user_id
    assert authenticated.json()["email"] == "user@example.com"


def test_userinfo_in_skip_auth_returns_bypass_token(client: TestClient) -> None:
    missing = client.get("/api/auth/userinfo")
    assert missing.status_code == 200
    assert missing.json()["access_token"]
    assert missing.json()["email"]


def test_cli_token_endpoint_is_gone(client: TestClient) -> None:
    response = client.post("/api/auth/cli/token", json={"code": "abc", "state": "xyz"})
    assert response.status_code == 410
    assert "deprecated" in response.json()["detail"].lower()


def test_cli_start_rejects_unknown_provider(client: TestClient) -> None:
    response = client.post("/api/auth/cli/start", json={"provider": "google"})
    assert response.status_code == 400
    assert "IBM" in response.json()["detail"]


def test_userinfo_without_auth_is_401_when_skip_auth_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SKIP_AUTH", "false")
    get_settings.cache_clear()
    app = FastAPI()
    app.include_router(router)
    try:
        response = TestClient(app).get("/api/auth/userinfo")
        assert response.status_code == 401
    finally:
        get_settings.cache_clear()


def test_oidc_config_reports_missing_discovery_and_upstream_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    get_settings.cache_clear()
    app = FastAPI()
    app.include_router(router)
    missing = TestClient(app).get("/api/auth/oidc-config")
    assert missing.status_code == 500

    class _Response:
        status_code = 503
        text = "unavailable"

        def json(self) -> dict[str, str]:
            return {}

    class _Client:
        async def __aenter__(self) -> "_Client":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def get(self, _url: str) -> _Response:
            return _Response()

    monkeypatch.setenv("OIDC_DISCOVERY_ENDPOINT", "https://oidc.example.com/.well-known/openid-configuration")
    get_settings.cache_clear()
    monkeypatch.setattr("rag_solution.router.auth_router.httpx.AsyncClient", _Client)
    failed = TestClient(app).get("/api/auth/oidc-config")
    assert failed.status_code == 503
    get_settings.cache_clear()


def test_cli_start_returns_browser_auth_url(client: TestClient) -> None:
    response = client.post("/api/auth/cli/start", json={"provider": "ibm", "callback_port": 9090})
    assert response.status_code == 200
    body = response.json()
    assert body["state"]
    assert "source=cli" in body["auth_url"]
    assert "9090" in body["auth_url"]
