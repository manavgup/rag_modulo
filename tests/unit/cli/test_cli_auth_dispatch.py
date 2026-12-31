"""Auth status and profile list dispatch from docs/specs/cli.md."""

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


class AuthAPI(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        payload = {"email": "dev@example.com", "uuid": "11111111-1111-1111-1111-111111111111"}
        code = 200 if path == "/api/auth/me" else 404
        if code == 404:
            payload = {"detail": "Not Found", "error": "Not Found"}
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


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
    server = ThreadingHTTPServer(("127.0.0.1", 0), AuthAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}"
    server.shutdown()
    thread.join(timeout=5)


def test_auth_status_prints_user_identity(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    login_code, login_output = run_cli(
        ["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path, monkeypatch, capsys
    )
    assert login_code == 0, login_output
    code, output = run_cli(["--api-url", api_url, "auth", "status"], tmp_path, monkeypatch, capsys)
    assert code == 0, output
    assert "dev@example.com" in output


def test_auth_status_without_token_exits_2(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["--api-url", api_url, "auth", "status"], tmp_path, monkeypatch, capsys)
    assert code == 2
    assert "Not authenticated" in output or "Error" in output


def test_auth_profiles_list_exits_0(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["--output", "json", "auth", "profiles", "list"], tmp_path, monkeypatch, capsys)
    assert code == 0, output
    assert "default" in output
