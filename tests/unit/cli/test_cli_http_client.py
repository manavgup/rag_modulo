"""CLI HTTP client contract tests against a real local HTTP server."""

# Expected behavior comes from docs/specs/cli.md.

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from rag_solution.cli.client import RAGAPIClient
from rag_solution.cli.config import RAGConfig
from rag_solution.cli.exceptions import APIError, AuthenticationError, RAGCLIError

pytestmark = pytest.mark.unit

TOKEN = "aaa.bbb.ccc"


class ClientAPI(BaseHTTPRequestHandler):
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
        if path == "/api/health":
            self._send(200, {"status": "healthy"})
            return
        if path == "/api/auth/me":
            if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                self._send(401, {"error": "Authentication failed"})
                return
            self._send(200, {"email": "dev@example.com"})
            return
        if path == "/api/forbidden":
            self._send(403, {"error": "forbidden"})
            return
        self._send(404, {"error": "missing"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        if path == "/api/search":
            payload = json.loads(raw or b"{}")
            self._send(200, {"answer": payload["question"]})
            return
        if path == "/upload":
            self._send(200, {"uploaded": True, "bytes": len(raw)})
            return
        self._send(404, {"error": "missing"})


@pytest.fixture
def api_url() -> Any:
    server = ThreadingHTTPServer(("127.0.0.1", 0), ClientAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}"
    server.shutdown()
    thread.join(timeout=5)


@pytest.fixture
def client(api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> RAGAPIClient:
    monkeypatch.setenv("HOME", str(tmp_path))
    return RAGAPIClient(RAGConfig(api_url=api_url, profile="client-test", timeout=5, max_retries=0))


def test_client_get_health(client: RAGAPIClient) -> None:
    assert client.get("/api/health") == {"status": "healthy"}
    assert client.test_connection() is True


def test_client_post_search(client: RAGAPIClient) -> None:
    assert client.post("/api/search", data={"question": "What is RAG?"}) == {"answer": "What is RAG?"}


def test_client_auth_header_round_trip(client: RAGAPIClient) -> None:
    client.set_auth_token(TOKEN)
    assert client.is_authenticated() is True
    assert client.get("/api/auth/me") == {"email": "dev@example.com"}
    client.logout()
    assert client.is_authenticated() is False
    with pytest.raises(AuthenticationError):
        client.get("/api/auth/me")


def test_client_404_raises_api_error(client: RAGAPIClient) -> None:
    with pytest.raises(APIError) as exc:
        client.get("/api/does-not-exist")
    assert exc.value.status_code == 404


def test_client_403_raises_api_error(client: RAGAPIClient) -> None:
    with pytest.raises(APIError) as exc:
        client.get("/api/forbidden")
    assert exc.value.status_code == 403


def test_client_file_upload(client: RAGAPIClient, tmp_path: Path) -> None:
    document = tmp_path / "notes.txt"
    document.write_text("hello", encoding="utf-8")
    result = client.post_file("/upload", document)
    assert result["uploaded"] is True
    assert result["bytes"] > 0


def test_client_missing_file_raises(client: RAGAPIClient, tmp_path: Path) -> None:
    with pytest.raises(RAGCLIError):
        client.post_file("/upload", tmp_path / "missing.txt")


def test_client_backend_down_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    client = RAGAPIClient(RAGConfig(api_url="http://127.0.0.1:9", profile="down", timeout=1, max_retries=0))
    with pytest.raises(APIError):
        client.get("/api/health")
    assert client.test_connection() is False
