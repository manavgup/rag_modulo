"""CLI auth commands exercised through the real rag-cli entry point."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from rag_solution.cli.main import main_cli

pytestmark = pytest.mark.unit

TOKEN = "aaa.bbb.ccc"


class _AuthAPI(BaseHTTPRequestHandler):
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
        if path == "/api/auth/me":
            self._send(200, {"uuid": "11111111-1111-1111-1111-111111111111", "email": "dev@example.com"})
            return
        self._send(404, {"detail": "Not Found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        if path == "/api/auth/login":
            self._send(405, {"detail": "Method Not Allowed"})
            return
        self._send(404, {"detail": "Not Found"})


@pytest.fixture
def api_url() -> Any:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _AuthAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}"
    server.shutdown()
    thread.join(timeout=5)


def test_auth_set_token_authenticates(api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    result = main_cli(["--api-url", api_url, "auth", "set-token", TOKEN])
    assert result.exit_code == 0
    assert result.output is not None
    assert "dev@example.com" in result.output
    token_file = tmp_path / ".rag-cli" / "tokens" / "default.json"
    stored = json.loads(token_file.read_text(encoding="utf-8"))
    assert stored["token"] == TOKEN


def test_auth_logout_clears_token(api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    login = main_cli(["--api-url", api_url, "auth", "set-token", TOKEN])
    assert login.exit_code == 0
    result = main_cli(["--api-url", api_url, "auth", "logout"])
    assert result.exit_code == 0
    token_file = tmp_path / ".rag-cli" / "tokens" / "default.json"
    assert not token_file.exists()


def test_auth_login_local_fails_without_password_login_route(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    result = main_cli(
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
        ]
    )
    assert result.exit_code == 1
    assert result.error is not None
