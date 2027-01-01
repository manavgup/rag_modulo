"""Auth CLI contract tests against a real local HTTP backend."""

# Expected behavior comes from docs/specs/cli.md.

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest

from rag_solution.cli.main import main_cli

pytestmark = pytest.mark.unit

TOKEN = "aaa.bbb.ccc"


class AuthAPI(BaseHTTPRequestHandler):
    status_overrides: ClassVar[dict[str, int]] = {}
    last_auth: ClassVar[str] = ""

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send(self, code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        type(self).last_auth = self.headers.get("Authorization", "")
        if path in self.status_overrides:
            self._send(self.status_overrides[path], {"detail": "forced", "error": "forced"})
            return
        if path == "/api/auth/me":
            self._send(200, {"uuid": "11111111-1111-1111-1111-111111111111", "email": "dev@example.com", "name": "Dev"})
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        if path == "/api/auth/cli/start":
            self._send(200, {"auth_url": "http://127.0.0.1/login", "session_id": "cli-session"})
            return
        if path == "/api/auth/cli/token":
            self._send(200, {"access_token": TOKEN})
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
    AuthAPI.status_overrides = {}
    AuthAPI.last_auth = ""
    server = ThreadingHTTPServer(("127.0.0.1", 0), AuthAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}"
    server.shutdown()
    thread.join(timeout=5)


def test_auth_set_token_stores_token_and_reports_user(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path, monkeypatch, capsys)
    assert code == 0, output
    assert "dev@example.com" in output
    stored = json.loads((tmp_path / ".rag-cli" / "tokens" / "default.json").read_text(encoding="utf-8"))
    assert stored["token"] == TOKEN
    assert AuthAPI.last_auth == f"Bearer {TOKEN}"


def test_auth_set_token_json_includes_username(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", api_url, "--output", "json", "auth", "set-token", TOKEN], tmp_path, monkeypatch, capsys
    )
    assert code == 0, output
    payload = json.loads(output)
    assert payload["username"] == "dev@example.com"
    assert payload["authenticated"] is True


def test_auth_logout_clears_token(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    login_code, login_output = run_cli(
        ["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path, monkeypatch, capsys
    )
    assert login_code == 0, login_output
    code, output = run_cli(["--api-url", api_url, "auth", "logout"], tmp_path, monkeypatch, capsys)
    assert code == 0, output
    assert "logged out" in output.lower()
    assert not (tmp_path / ".rag-cli" / "tokens" / "default.json").exists()


def test_auth_set_token_missing_argument_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["auth", "set-token"], tmp_path, monkeypatch, capsys)
    assert code == 2
    assert "required" in output


def test_auth_login_missing_username_fails(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", api_url, "auth", "login", "--password", "unused", "--no-interactive"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code != 0
    assert "Username" in output or "Error" in output


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1077 rejected token should exit 2")
def test_auth_set_token_rejected_by_api_exits_2(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    AuthAPI.status_overrides["/api/auth/me"] = 401
    code, output = run_cli(["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path, monkeypatch, capsys)
    assert code == 2
    assert "Error" in output or "Token" in output
    assert not (tmp_path / ".rag-cli" / "tokens" / "default.json").exists()


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1073 auth login posts /api/auth/login; a successful login contract must store a token",
)
def test_auth_login_local_stores_token(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        [
            "--api-url",
            api_url,
            "auth",
            "login",
            "--username",
            "dev@example.com",
            "--password",
            "unused",
            "--no-interactive",
        ],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    stored = json.loads((tmp_path / ".rag-cli" / "tokens" / "default.json").read_text(encoding="utf-8"))
    assert stored["token"] == TOKEN


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1073 auth status is documented and handled, but missing from the parser",
)
def test_auth_status_reports_authenticated_user(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    login_code, login_output = run_cli(
        ["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path, monkeypatch, capsys
    )
    assert login_code == 0, login_output
    code, output = run_cli(["--api-url", api_url, "auth", "status"], tmp_path, monkeypatch, capsys)
    assert code == 0, output
    assert "dev@example.com" in output or "Authenticated" in output


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1073 auth profiles list is advertised by --help but not dispatched"
)
def test_auth_profiles_list_succeeds(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["--api-url", api_url, "auth", "profiles", "list"], tmp_path, monkeypatch, capsys)
    assert code == 0, output


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1077 backend-down set-token exits 1, contract exit code is 3"
)
def test_auth_set_token_backend_down_exit_3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", "http://127.0.0.1:9", "--timeout", "1", "auth", "set-token", TOKEN],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 3
    assert "Error" in output or "failed" in output.lower()
