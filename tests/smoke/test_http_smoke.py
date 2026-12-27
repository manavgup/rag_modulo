"""Critical HTTP smoke contract for the isolated E2E stack, not an in-process client."""

import json
import os
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID, uuid4

import pytest

pytestmark = pytest.mark.smoke


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


@pytest.fixture(scope="module")
def base_url() -> str:
    """Require an explicit loopback-only isolated runner endpoint."""
    url = os.environ.get("E2E_BASE_URL", "")
    parsed = urlsplit(url)
    assert parsed.scheme == "http" and parsed.hostname == "127.0.0.1" and parsed.port
    assert not (parsed.username or parsed.password or parsed.query or parsed.fragment)
    assert parsed.path in ("", "/")
    assert os.environ.get("SMOKE_AUTH_MODE") == "mock", "Run via the isolated --smoke runner"
    return url.rstrip("/")


def _http(
    base_url: str,
    method: str,
    path: str,
    expected: int,
    payload: dict[str, Any] | None = None,
    *,
    mock_role: str | None = None,
) -> Any:
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if mock_role is not None:
        # Supported only in this isolated SKIP_AUTH runner; never bypass the decorator.
        headers["X-User-Role"] = mock_role
    body = json.dumps(payload).encode() if payload is not None else None
    request = Request(
        base_url + path,
        data=body,
        method=method,
        headers=headers,
    )
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=30) as response:
            status, raw = response.status, response.read()
    except HTTPError as error:
        status, raw = error.code, error.read()
    assert status == expected, f"{method} {path}: expected HTTP {expected}, got {status}; {raw[:500]!r}"
    print(f"{method} {path}: HTTP {status}", flush=True)
    if expected == 204:
        assert not raw, "HTTP 204 unexpectedly returned a body"
        return None
    return json.loads(raw)


def test_real_service_health(base_url: str) -> None:
    """Assert named real dependencies, not just a 200 or aggregate status."""
    result = _http(base_url, "GET", "/api/health", 200)
    assert result["status"] == "healthy"
    components = result["components"]
    for component in ("datastore", "vectordb", "file_system"):
        assert components[component]["status"] == "healthy", f"{component}: {components[component]}"
    # This suite deliberately has no live WatsonX credentials.
    assert components["watsonx"]["status"] == "skipped"
    print("Postgres, Milvus and filesystem health: healthy; external WatsonX: intentionally unconfigured")


def test_mock_identity_is_persisted(base_url: str) -> None:
    """Mock auth is explicit; prove its user is a real row, not a fallback UUID."""
    identity = _http(base_url, "GET", "/api/auth/me", 200)
    user_id = str(UUID(identity["uuid"]))
    assert identity["email"] and identity["role"] == "admin"
    regular_identity = _http(base_url, "GET", "/api/auth/me", 200, mock_role="user")
    assert regular_identity["uuid"] == user_id and regular_identity["role"] == "user"
    user = _http(base_url, "GET", f"/api/users/{user_id}", 200, mock_role="user")
    assert user["id"] == user_id and user["email"] == identity["email"]
    # Preserve the route's existing role requirement and self-only access.
    _http(base_url, "GET", f"/api/users/{user_id}", 403, mock_role="admin")
    _http(base_url, "GET", f"/api/users/{uuid4()}", 403, mock_role="user")


def test_collection_create_read_delete(base_url: str) -> None:
    """Exercise real DB and vector-store operations without model inference."""
    name = f"smoke-{uuid4().hex}"
    created = _http(base_url, "POST", "/api/collections", 200, {"name": name, "is_private": True})
    collection_id = str(UUID(created["id"]))
    try:
        assert created["name"] == name and created["is_private"] is True
        assert created["vector_db_name"]
        fetched = _http(base_url, "GET", f"/api/collections/{collection_id}", 200)
        assert fetched["id"] == collection_id and fetched["name"] == name
        assert fetched["vector_db_name"] == created["vector_db_name"]
        listed = _http(base_url, "GET", "/api/collections", 200)
        assert sum(item["id"] == collection_id for item in listed) == 1
    finally:
        _http(base_url, "DELETE", f"/api/collections/{collection_id}", 204)
    remaining = _http(base_url, "GET", "/api/collections", 200)
    assert not any(item["id"] == collection_id for item in remaining)
