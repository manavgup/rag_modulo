"""CLI search commands exercised through the real rag-cli entry point."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from rag_solution.cli.main import main_cli
from rag_solution.cli.search_cli import main_search_cli

pytestmark = pytest.mark.unit

TOKEN = "aaa.bbb.ccc"
USER_ID = "11111111-1111-1111-1111-111111111111"
COLLECTION_ID = "22222222-2222-2222-2222-222222222222"


class _SearchAPI(BaseHTTPRequestHandler):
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
            self._send(200, {"uuid": USER_ID, "id": USER_ID, "email": "dev@example.com"})
            return
        self._send(404, {"detail": "Not Found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if path == "/api/search":
            self._send(
                200,
                {
                    "answer": f"Grounded answer for {payload['question']}",
                    "sources": [{"document_name": "ml-notes.txt", "score": 0.86}],
                    "rewritten_question": payload["question"],
                },
            )
            return
        self._send(404, {"detail": "Not Found"})


@pytest.fixture
def api_url() -> Any:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _SearchAPI)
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


def test_search_query_prints_answer(logged_in: str, capsys: pytest.CaptureFixture[str]) -> None:
    result = main_cli(
        ["--api-url", logged_in, "--output", "json", "search", "query", COLLECTION_ID, "What is machine learning?"]
    )
    captured = capsys.readouterr()
    assert result.exit_code == 0
    payload = json.loads(captured.out)
    assert payload["answer"] == "Grounded answer for What is machine learning?"
    assert payload["sources"][0]["document_name"] == "ml-notes.txt"


def test_search_query_requires_login(api_url: str, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    result = main_cli(["--api-url", api_url, "search", "query", COLLECTION_ID, "What is machine learning?"])
    assert result.exit_code == 1
    assert result.error is not None
    assert "Authentication required" in result.error


def test_search_explain_reports_missing_route(logged_in: str) -> None:
    result = main_cli(["--api-url", logged_in, "search", "explain", COLLECTION_ID, "What is machine learning?"])
    assert result.exit_code == 1
    assert result.error is not None


def test_rag_search_entry_point_prints_answer(logged_in: str, capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main_search_cli(
        ["--api-url", logged_in, "--collection", COLLECTION_ID, "--output", "json", "What is RAG?"]
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["answer"] == "Grounded answer for What is RAG?"
