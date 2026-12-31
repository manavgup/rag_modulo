"""CLI HTTP client contract tests against a real local HTTP server."""

# Expected behavior comes from docs/specs/cli.md.

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlparse

import pytest

from rag_solution.cli.client import RAGAPIClient
from rag_solution.cli.config import RAGConfig
from rag_solution.cli.exceptions import APIError, AuthenticationError, RAGCLIError

pytestmark = pytest.mark.unit

TOKEN = "aaa.bbb.ccc"


class ClientAPI(BaseHTTPRequestHandler):
    last_auth: ClassVar[str] = ""
    last_query: ClassVar[str] = ""
    last_method: ClassVar[str] = ""

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send(self, code: int, payload: dict[str, Any] | list[Any] | None, raw: bytes | None = None) -> None:
        body = raw if raw is not None else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json" if raw is None else "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        type(self).last_auth = self.headers.get("Authorization", "")
        type(self).last_query = parsed.query
        type(self).last_method = "GET"
        if parsed.path == "/api/health":
            self._send(200, {"status": "healthy"})
            return
        if parsed.path == "/api/auth/me":
            if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                self._send(401, {"error": "Authentication failed"})
                return
            self._send(200, {"email": "dev@example.com"})
            return
        if parsed.path == "/api/forbidden":
            self._send(403, {"error": "forbidden"})
            return
        if parsed.path == "/api/empty":
            self._send(200, None, raw=b"")
            return
        if parsed.path == "/api/text":
            self._send(200, None, raw=b"plain-text")
            return
        self._send(404, {"error": "missing"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        type(self).last_method = "POST"
        type(self).last_auth = self.headers.get("Authorization", "")
        if path == "/api/search":
            payload = json.loads(raw or b"{}")
            self._send(200, {"answer": payload["question"]})
            return
        if path == "/upload":
            self._send(200, {"uploaded": True, "bytes": len(raw)})
            return
        self._send(404, {"error": "missing"})

    def do_PUT(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        type(self).last_method = "PUT"
        if path == "/api/collections/1":
            self._send(200, {"id": "1", "name": payload["name"]})
            return
        self._send(404, {"error": "missing"})

    def do_DELETE(self) -> None:
        path = self.path.split("?", 1)[0]
        type(self).last_method = "DELETE"
        if path == "/api/collections/1":
            self._send(200, {"deleted": True})
            return
        self._send(404, {"error": "missing"})


@pytest.fixture
def api_url() -> Any:
    ClientAPI.last_auth = ""
    ClientAPI.last_query = ""
    ClientAPI.last_method = ""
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
    assert ClientAPI.last_method == "GET"


def test_client_get_sends_query_params(client: RAGAPIClient) -> None:
    client.get("/api/health", params={"limit": "2"})
    assert parse_qs(ClientAPI.last_query)["limit"] == ["2"]


def test_client_post_search(client: RAGAPIClient) -> None:
    assert client.post("/api/search", data={"question": "What is RAG?"}) == {"answer": "What is RAG?"}


def test_client_put_and_delete(client: RAGAPIClient) -> None:
    assert client.put("/api/collections/1", data={"name": "renamed"}) == {"id": "1", "name": "renamed"}
    assert client.delete("/api/collections/1") == {"deleted": True}


def test_client_empty_success_body(client: RAGAPIClient) -> None:
    assert client.get("/api/empty") == {"success": True}


def test_client_non_json_success_body(client: RAGAPIClient) -> None:
    assert client.get("/api/text") == {"content": "plain-text"}


def test_client_auth_header_round_trip(client: RAGAPIClient) -> None:
    client.set_auth_token(TOKEN)
    assert client.is_authenticated() is True
    assert client.get("/api/auth/me") == {"email": "dev@example.com"}
    assert ClientAPI.last_auth == f"Bearer {TOKEN}"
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
