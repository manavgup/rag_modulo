"""Auth CLI contract tests against a real local HTTP backend."""

# Expected behavior comes from docs/specs/cli.md.

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.unit

TOKEN = "aaa.bbb.ccc"
REPO = Path(__file__).resolve().parents[3]


class AuthAPI(BaseHTTPRequestHandler):
    status_overrides: dict[str, int] = {}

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
        if path in self.status_overrides:
            self._send(self.status_overrides[path], {"detail": "forced", "error": "forced"})
            return
        if path == "/api/auth/me":
            self._send(200, {"uuid": "11111111-1111-1111-1111-111111111111", "email": "dev@example.com"})
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if path in self.status_overrides:
            self._send(self.status_overrides[path], {"detail": "forced", "error": "forced"})
            return
        if path == "/api/auth/login":
            self._send(405, {"detail": "Method Not Allowed", "error": "Method Not Allowed"})
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})


def run_cli(args: list[str], home: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["PYTHONPATH"] = str(REPO / "backend")
    return subprocess.run(
        [sys.executable, "-m", "rag_solution.cli.main", *args],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )


@pytest.fixture
def api_url() -> Any:
    AuthAPI.status_overrides = {}
    server = ThreadingHTTPServer(("127.0.0.1", 0), AuthAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}"
    server.shutdown()
    thread.join(timeout=5)


def test_auth_set_token_stores_token_and_reports_user(api_url: str, tmp_path: Path) -> None:
    result = run_cli(["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "dev@example.com" in result.stdout
    stored = json.loads((tmp_path / ".rag-cli" / "tokens" / "default.json").read_text(encoding="utf-8"))
    assert stored["token"] == TOKEN


def test_auth_logout_clears_token(api_url: str, tmp_path: Path) -> None:
    login = run_cli(["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path)
    assert login.returncode == 0
    result = run_cli(["--api-url", api_url, "auth", "logout"], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (tmp_path / ".rag-cli" / "tokens" / "default.json").exists()


def test_auth_set_token_missing_argument_exits_2(tmp_path: Path) -> None:
    result = run_cli(["auth", "set-token"], tmp_path)
    assert result.returncode == 2
    assert "required" in result.stderr


def test_auth_set_token_rejected_by_api_exits_1(api_url: str, tmp_path: Path) -> None:
    AuthAPI.status_overrides["/api/auth/me"] = 401
    result = run_cli(["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path)
    assert result.returncode == 1
    assert "Error" in result.stdout + result.stderr or "Token" in result.stdout + result.stderr


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1073 auth login posts /api/auth/login; a successful login contract must store a token")
def test_auth_login_local_stores_token(api_url: str, tmp_path: Path) -> None:
    result = run_cli(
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
    )
    assert result.returncode == 0, result.stdout + result.stderr
    stored = json.loads((tmp_path / ".rag-cli" / "tokens" / "default.json").read_text(encoding="utf-8"))
    assert stored["token"] == TOKEN


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1073 auth status is documented and handled, but missing from the parser")
def test_auth_status_reports_authenticated_user(api_url: str, tmp_path: Path) -> None:
    login = run_cli(["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path)
    assert login.returncode == 0
    result = run_cli(["--api-url", api_url, "auth", "status"], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "dev@example.com" in result.stdout or "Authenticated" in result.stdout


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1073 auth profiles list is advertised by --help but not dispatched")
def test_auth_profiles_list_succeeds(api_url: str, tmp_path: Path) -> None:
    result = run_cli(["--api-url", api_url, "auth", "profiles", "list"], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1077 backend-down set-token exits 1, contract exit code is 3")
def test_auth_set_token_backend_down_exit_3(tmp_path: Path) -> None:
    result = run_cli(["--api-url", "http://127.0.0.1:9", "--timeout", "1", "auth", "set-token", TOKEN], tmp_path)
    assert result.returncode == 3
