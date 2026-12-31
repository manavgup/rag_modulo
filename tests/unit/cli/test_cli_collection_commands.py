"""CLI collection commands exercised through the real rag-cli entry point."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from rag_solution.cli.main import main_cli

pytestmark = pytest.mark.unit

TOKEN = "aaa.bbb.ccc"
COLLECTION_ID = "22222222-2222-2222-2222-222222222222"
COLLECTION = {
    "id": COLLECTION_ID,
    "name": "cli-live-ml",
    "status": "created",
    "is_private": False,
}


class _CollectionAPI(BaseHTTPRequestHandler):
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
        if path == "/api/auth/me":
            self._send(200, {"uuid": "11111111-1111-1111-1111-111111111111", "email": "dev@example.com"})
            return
        if path == "/api/collections":
            self._send(200, [COLLECTION])
            return
        if path == f"/api/collections/{COLLECTION_ID}":
            self._send(200, COLLECTION)
            return
        self._send(404, {"detail": "Not Found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if path == "/api/collections":
            created = dict(COLLECTION)
            created["name"] = payload["name"]
            self._send(200, created)
            return
        self._send(404, {"detail": "Not Found"})


@pytest.fixture
def api_url() -> Any:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _CollectionAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}"
    server.shutdown()
    thread.join(timeout=5)


@pytest.fixture
def logged_in(api_url: str, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("HOME", str(tmp_path))
    result = main_cli(["--api-url", api_url, "auth", "set-token", TOKEN])
    assert result.exit_code == 0
    return api_url


def test_collections_list_prints_created_collection(logged_in: str, capsys: pytest.CaptureFixture[str]) -> None:
    result = main_cli(["--api-url", logged_in, "--output", "json", "collections", "list"])
    captured = capsys.readouterr()
    assert result.exit_code == 0
    payload = json.loads(captured.out)
    assert payload["total"] == 1
    assert payload["collections"][0]["name"] == "cli-live-ml"


def test_collections_create_prints_new_collection(logged_in: str, capsys: pytest.CaptureFixture[str]) -> None:
    result = main_cli(["--api-url", logged_in, "--output", "json", "collections", "create", "research-notes"])
    captured = capsys.readouterr()
    assert result.exit_code == 0
    payload = json.loads(captured.out)
    assert payload["id"] == COLLECTION_ID
    assert payload["name"] == "research-notes"


def test_collections_show_is_not_dispatched(logged_in: str) -> None:
    result = main_cli(["--api-url", logged_in, "collections", "show", COLLECTION_ID])
    assert result.exit_code == 1
    assert result.error is not None
    assert "Unknown collections command" in result.error
