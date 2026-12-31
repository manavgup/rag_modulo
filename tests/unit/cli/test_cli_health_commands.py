"""Health CLI contract tests against a real local HTTP backend."""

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


class HealthAPI(BaseHTTPRequestHandler):
    status_overrides: dict[str, int] = {}
    health_status = "healthy"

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
        if path == "/api/health":
            if self.health_status != "healthy":
                self._send(503, {"detail": "unhealthy", "status": self.health_status})
                return
            self._send(200, {"status": "healthy", "components": {"datastore": {"status": "healthy"}}})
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
    HealthAPI.status_overrides = {}
    HealthAPI.health_status = "healthy"
    server = ThreadingHTTPServer(("127.0.0.1", 0), HealthAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}"
    server.shutdown()
    thread.join(timeout=5)


def test_health_check_reports_healthy(api_url: str, tmp_path: Path) -> None:
    result = run_cli(["--api-url", api_url, "--output", "json", "health", "check"], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["checks"][0]["status"] == "healthy"


def test_health_check_unhealthy_exits_1(api_url: str, tmp_path: Path) -> None:
    HealthAPI.health_status = "unhealthy"
    result = run_cli(["--api-url", api_url, "health", "check"], tmp_path)
    assert result.returncode == 1
    assert "Error" in result.stdout + result.stderr or "failed" in result.stdout + result.stderr


def test_health_missing_subcommand_fails(tmp_path: Path) -> None:
    result = run_cli(["health"], tmp_path)
    assert result.returncode != 0


def test_health_unknown_subcommand_exits_2(tmp_path: Path) -> None:
    result = run_cli(["health", "nope"], tmp_path)
    assert result.returncode == 2


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1075 health check --database calls missing /api/health/database")
def test_health_database_check_succeeds(api_url: str, tmp_path: Path) -> None:
    login = run_cli(["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path)
    assert login.returncode == 0
    result = run_cli(["--api-url", api_url, "--output", "json", "health", "check", "--database"], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1075 health check --vector-db calls missing /api/health/vector-db")
def test_health_vector_db_check_succeeds(api_url: str, tmp_path: Path) -> None:
    login = run_cli(["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path)
    assert login.returncode == 0
    result = run_cli(["--api-url", api_url, "--output", "json", "health", "check", "--vector-db"], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1077 backend-down health check exits 1, contract exit code is 3")
def test_health_backend_down_exit_3(tmp_path: Path) -> None:
    result = run_cli(["--api-url", "http://127.0.0.1:9", "--timeout", "1", "health", "check"], tmp_path)
    assert result.returncode == 3
    assert "Error" in result.stdout + result.stderr or "failed" in (result.stdout + result.stderr).lower()
