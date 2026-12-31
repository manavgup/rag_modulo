"""Health CLI contract tests against a real local HTTP backend."""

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


class HealthAPI(BaseHTTPRequestHandler):
    status_overrides: ClassVar[dict[str, int]] = {}
    health_status: ClassVar[str] = "healthy"
    last_path: ClassVar[str] = ""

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
        type(self).last_path = path
        if path in self.status_overrides:
            self._send(self.status_overrides[path], {"detail": "forced", "error": "forced"})
            return
        if path == "/api/auth/me":
            self._send(200, {"uuid": "11111111-1111-1111-1111-111111111111", "email": "dev@example.com"})
            return
        if path == "/api/health":
            self._send(200, {"status": self.health_status, "components": {"datastore": {"status": self.health_status}}})
            return
        if path == "/api/version":
            self._send(200, {"version": "0.1.0"})
            return
        if path == "/api/health/diagnostics":
            self._send(200, {"issues": [], "warnings": []})
            return
        if path == "/api/health/metrics":
            self._send(200, {"requests": 1})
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


def run_admin(
    args: list[str], home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    monkeypatch.setenv("HOME", str(home))
    try:
        code = main_admin_cli(args)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    captured = capsys.readouterr()
    return code, captured.out + captured.err


@pytest.fixture
def api_url() -> Any:
    HealthAPI.status_overrides = {}
    HealthAPI.health_status = "healthy"
    HealthAPI.last_path = ""
    server = ThreadingHTTPServer(("127.0.0.1", 0), HealthAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}"
    server.shutdown()
    thread.join(timeout=5)


def test_health_check_reports_healthy(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["--api-url", api_url, "--output", "json", "health", "check"], tmp_path, monkeypatch, capsys)
    assert code == 0, output
    assert json.loads(output)["checks"][0]["status"] == "healthy"
    assert HealthAPI.last_path == "/api/health"


def test_health_check_api_flag_uses_health_route(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", api_url, "--output", "json", "health", "check", "--api"], tmp_path, monkeypatch, capsys
    )
    assert code == 0, output
    assert json.loads(output)["checks"][0]["status"] == "healthy"


def test_health_check_unhealthy_exits_1(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    HealthAPI.health_status = "unhealthy"
    code, output = run_cli(["--api-url", api_url, "health", "check"], tmp_path, monkeypatch, capsys)
    assert code == 1
    assert "Error" in output or "failed" in output.lower() or "unhealthy" in output.lower()


def test_health_check_api_404_exits_1(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    HealthAPI.status_overrides["/api/health"] = 404
    code, output = run_cli(["--api-url", api_url, "health", "check"], tmp_path, monkeypatch, capsys)
    assert code == 1
    assert "Error" in output


def test_health_unknown_subcommand_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["health", "nope"], tmp_path, monkeypatch, capsys)
    assert code == 2
    assert "nope" in output or "invalid choice" in output


def test_admin_health_version_and_diagnostics(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    login_code, login_output = run_cli(
        ["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path, monkeypatch, capsys
    )
    assert login_code == 0, login_output
    version_code, version_output = run_admin(
        ["--api-url", api_url, "--output", "json", "health", "version"], tmp_path, monkeypatch, capsys
    )
    diag_code, diag_output = run_admin(
        ["--api-url", api_url, "--output", "json", "health", "diagnostics"], tmp_path, monkeypatch, capsys
    )
    metrics_code, metrics_output = run_admin(
        ["--api-url", api_url, "--output", "json", "health", "metrics"], tmp_path, monkeypatch, capsys
    )
    assert version_code == 0, version_output
    assert "0.1.0" in version_output
    assert diag_code == 0, diag_output
    assert metrics_code == 0, metrics_output


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1075 health check --database calls missing /api/health/database"
)
def test_health_database_check_succeeds(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    login_code, login_output = run_cli(
        ["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path, monkeypatch, capsys
    )
    assert login_code == 0, login_output
    code, output = run_cli(["--api-url", api_url, "health", "check", "--database"], tmp_path, monkeypatch, capsys)
    assert code == 0, output


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1075 health check --vector-db calls missing /api/health/vector-db"
)
def test_health_vector_db_check_succeeds(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    login_code, login_output = run_cli(
        ["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path, monkeypatch, capsys
    )
    assert login_code == 0, login_output
    code, output = run_cli(["--api-url", api_url, "health", "check", "--vector-db"], tmp_path, monkeypatch, capsys)
    assert code == 0, output


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1077 backend-down health check exits 1, contract exit code is 3"
)
def test_health_backend_down_exit_3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", "http://127.0.0.1:9", "--timeout", "1", "health", "check"], tmp_path, monkeypatch, capsys
    )
    assert code == 3
    assert "Error" in output or "failed" in output.lower()
