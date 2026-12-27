"""Exercise the real user GET route and authorization chain without an IdP or database."""

from datetime import UTC, datetime
from secrets import token_urlsafe
from unittest.mock import Mock
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import authentication_middleware
from core.authentication_middleware import AuthenticationMiddleware
from core.config import get_settings
from rag_solution.file_management.database import get_db
from rag_solution.router.user_routes import base
from rag_solution.schemas.user_schema import UserOutput
from rag_solution.services.user_service import UserService

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("role", "own_user", "expected_status", "lookup_expected"),
    [
        ("user", True, 200, True),
        (None, True, 401, False),
        ("user", False, 403, False),
        ("admin", True, 403, True),
    ],
    ids=["own-user", "anonymous", "cross-user", "wrong-role"],
)
def test_get_user_authorization(
    monkeypatch: pytest.MonkeyPatch,
    role: str | None,
    own_user: bool,
    expected_status: int,
    lookup_expected: bool,
) -> None:
    """Keep the real middleware, dependency, decorator and route; replace only external IO."""
    for flag in ("SKIP_AUTH", "DEVELOPMENT_MODE", "TESTING"):
        monkeypatch.setenv(flag, "false")

    user_id = uuid4()
    row = UserOutput(
        id=user_id,
        ibm_id="test-subject",
        email="route-test@example.com",
        name="Route Test",
        role="user",
        preferred_provider_id=None,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    lookup = Mock(return_value=row)
    monkeypatch.setattr(UserService, "get_user_by_id", lookup)

    # Replace the external IdP boundary with a locally signed, verified JWT.
    # Do not use the universal test token or the development bypass.
    signing_key = token_urlsafe(32)
    monkeypatch.setattr(
        authentication_middleware,
        "verify_jwt_token",
        lambda token: jwt.decode(token, signing_key, algorithms=["HS256"]),
    )

    app = FastAPI()
    app.add_middleware(AuthenticationMiddleware)
    app.include_router(base.router, prefix="/api/users")
    settings = get_settings().model_copy(update={"skip_auth": False})
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = lambda: Mock()

    target: UUID = user_id if own_user else uuid4()
    headers = {}
    if role is not None:
        token = jwt.encode(
            {"sub": row.ibm_id, "email": row.email, "name": row.name, "uuid": str(user_id), "role": role},
            signing_key,
            algorithm="HS256",
        )
        headers = {"Authorization": f"Bearer {token}"}

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(f"/api/users/{target}", headers=headers)

    assert response.status_code == expected_status, response.text
    if expected_status == 200:
        assert response.json()["id"] == str(user_id)
        assert response.json()["email"] == row.email
    if lookup_expected:
        lookup.assert_called_once_with(user_id)
    else:
        lookup.assert_not_called()
