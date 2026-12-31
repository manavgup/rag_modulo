"""Admin CLI contract tests against a real local HTTP backend."""

# Expected behavior comes from docs/specs/cli.md.

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from rag_solution.cli.admin_cli import main_admin_cli

pytestmark = pytest.mark.unit


class AdminAPI(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        payload = {"status": "healthy"} if path == "/api/health" else {"detail": "Not Found"}
        code = 200 if path == "/api/health" else 404
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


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
    server = ThreadingHTTPServer(("127.0.0.1", 0), AdminAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}"
    server.shutdown()
    thread.join(timeout=5)


def test_admin_health_check(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_admin(
        ["--api-url", api_url, "--output", "json", "health", "check"], tmp_path, monkeypatch, capsys
    )
    assert code == 0, output
    assert "healthy" in output


def test_admin_config_show(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, output = run_admin(["--output", "json", "config", "show"], tmp_path, monkeypatch, capsys)
    assert code == 0, output
    assert json.loads(output)["current_profile"] == "default"


def test_admin_missing_command_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_admin([], tmp_path, monkeypatch, capsys)
    assert code != 0
    assert output == "" or "usage" in output.lower() or code in (1, 2)


def test_admin_unknown_command_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_admin(["nope"], tmp_path, monkeypatch, capsys)
    assert code == 2
    assert "nope" in output or "invalid choice" in output
