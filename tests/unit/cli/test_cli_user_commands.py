"""User CLI contract tests against a real local HTTP backend."""

# Expected behavior comes from docs/specs/cli.md.

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest

from rag_solution.cli.admin_cli import main_admin_cli
from rag_solution.cli.main import main_cli

pytestmark = pytest.mark.unit

TOKEN = "aaa.bbb.ccc"
USER_ID = "11111111-1111-1111-1111-111111111111"
USER = {"id": USER_ID, "email": "dev@example.com", "name": "Dev", "role": "admin"}


class UserAPI(BaseHTTPRequestHandler):
    status_overrides: ClassVar[dict[str, int]] = {}
    last_create: ClassVar[dict[str, Any]] = {}
    last_update: ClassVar[dict[str, Any]] = {}

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send(self, code: int, payload: dict[str, Any] | list[Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path in self.status_overrides:
            self._send(self.status_overrides[path], {"detail": "forced", "error": "forced"})
            return
        if path == "/api/auth/me":
            self._send(200, {"uuid": USER_ID, "id": "test_user_id", "email": "dev@example.com"})
            return
        if path == f"/api/users/{USER_ID}":
            self._send(200, USER)
            return
        if path == "/api/users/by-email/dev@example.com":
            self._send(200, USER)
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if path in ("/api/users", "/api/users/"):
            type(self).last_create = payload
            if "ibm_id" not in payload:
                self._send(422, {"detail": "ibm_id required", "error": "ibm_id required"})
                return
            created = dict(USER)
            created["email"] = payload["email"]
            created["name"] = payload["name"]
            self._send(200, created)
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_PUT(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if path == f"/api/users/{USER_ID}":
            type(self).last_update = payload
            updated = dict(USER)
            updated.update(payload)
            self._send(200, updated)
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_DELETE(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == f"/api/users/{USER_ID}":
            self._send(200, {"deleted": True})
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})


def run_cli(
    args: list[str], home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    monkeypatch.setenv("HOME", str(home))
    try:
        code = main_cli(args).exit_code
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    captured = capsys.readouterr()
    return code, captured.out + captured.err


@pytest.fixture
def api_url() -> Any:
    UserAPI.status_overrides = {}
    UserAPI.last_create = {}
    UserAPI.last_update = {}
    server = ThreadingHTTPServer(("127.0.0.1", 0), UserAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}"
    server.shutdown()
    thread.join(timeout=5)


@pytest.fixture
def logged_in(api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> str:
    code, output = run_cli(["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path, monkeypatch, capsys)
    assert code == 0, output
    return api_url


def test_users_show_prints_user(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "users", "show", USER_ID], tmp_path, monkeypatch, capsys
    )
    assert code == 0, output
    assert json.loads(output)["email"] == "dev@example.com"


def test_users_show_by_email(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "users", "show", "dev@example.com"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert json.loads(output)["id"] == USER_ID


def test_users_update_sends_name(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "users", "update", USER_ID, "--name", "Renamed"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert UserAPI.last_update["name"] == "Renamed"


def test_users_delete_succeeds(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "users", "delete", USER_ID, "--force"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output


def test_users_show_missing_argument_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["users", "show"], tmp_path, monkeypatch, capsys)
    assert code == 2
    assert "required" in output


def test_users_show_api_404_exits_1(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    UserAPI.status_overrides[f"/api/users/{USER_ID}"] = 404
    code, output = run_cli(["--api-url", logged_in, "users", "show", USER_ID], tmp_path, monkeypatch, capsys)
    assert code == 1
    assert "Error" in output


def test_admin_users_show(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    code = main_admin_cli(["--api-url", logged_in, "--output", "json", "users", "show", USER_ID])
    output = capsys.readouterr()
    assert code == 0, output.out + output.err
    assert "dev@example.com" in output.out


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1100 users list calls GET /api/users, which is not a list route"
)
def test_users_list_prints_users(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "users", "list", "--role", "admin", "--team", "ml", "--active"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert "dev@example.com" in output


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1101 users create omits required ibm_id")
def test_users_create_succeeds(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "users", "create", "new@example.com", "--name", "New User"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert UserAPI.last_create.get("ibm_id")


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1098 GET /api/users/{uuid} must return the user")
def test_users_show_uuid_contract(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    UserAPI.status_overrides[f"/api/users/{USER_ID}"] = 500
    code, output = run_cli(["--api-url", logged_in, "users", "show", USER_ID], tmp_path, monkeypatch, capsys)
    assert code == 0, output


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1077 unauthenticated users show exits 1, contract exit code is 2"
)
def test_users_show_requires_login_exit_2(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["--api-url", api_url, "users", "show", USER_ID], tmp_path, monkeypatch, capsys)
    assert code == 2
    assert "Authentication required" in output
