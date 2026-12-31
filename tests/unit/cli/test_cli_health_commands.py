"""CLI health commands exercised through the real rag-cli entry point."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from rag_solution.cli.main import main_cli

pytestmark = pytest.mark.unit


class _HealthAPI(BaseHTTPRequestHandler):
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
        if path == "/api/health":
            self._send(
                200,
                {
                    "status": "healthy",
                    "components": {
                        "vectordb": {"status": "healthy"},
                        "datastore": {"status": "healthy"},
                    },
                },
            )
            return
        self._send(404, {"detail": "Not Found"})


@pytest.fixture
def api_url() -> Any:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _HealthAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}"
    server.shutdown()
    thread.join(timeout=5)


def test_health_check_reports_healthy(api_url: str, tmp_path: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    result = main_cli(["--api-url", api_url, "--output", "json", "health", "check"])
    captured = capsys.readouterr()
    assert result.exit_code == 0
    payload = json.loads(captured.out)
    assert payload["checks"][0]["status"] == "healthy"


def test_health_database_flag_reports_missing_route(
    api_url: str, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    result = main_cli(["--api-url", api_url, "health", "check", "--database"])
    assert result.exit_code == 1
    assert result.error is not None
