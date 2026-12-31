"""Search CLI contract tests against a real local HTTP backend."""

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
USER_ID = "11111111-1111-1111-1111-111111111111"
COLLECTION_ID = "22222222-2222-2222-2222-222222222222"
REPO = Path(__file__).resolve().parents[3]


class SearchAPI(BaseHTTPRequestHandler):
    status_overrides: dict[str, int] = {}
    last_search: dict[str, Any] = {}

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
            self._send(200, {"uuid": USER_ID, "id": USER_ID, "email": "dev@example.com"})
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if path in self.status_overrides:
            self._send(self.status_overrides[path], {"detail": "forced", "error": "forced"})
            return
        if path == "/api/search":
            type(self).last_search = payload
            self._send(
                200,
                {
                    "answer": f"Grounded answer for {payload['question']}",
                    "sources": [{"document_name": "ml-notes.txt", "score": 0.86}],
                    "rewritten_question": payload["question"],
                },
            )
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})


def run_module(module: str, args: list[str], home: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["PYTHONPATH"] = str(REPO / "backend")
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )


@pytest.fixture
def api_url() -> Any:
    SearchAPI.status_overrides = {}
    SearchAPI.last_search = {}
    server = ThreadingHTTPServer(("127.0.0.1", 0), SearchAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}"
    server.shutdown()
    thread.join(timeout=5)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture
def logged_in(api_url: str, home: Path) -> str:
    result = run_module("rag_solution.cli.main", ["--api-url", api_url, "auth", "set-token", TOKEN], home)
    assert result.returncode == 0, result.stdout + result.stderr
    return api_url


def test_search_query_prints_grounded_answer(logged_in: str, home: Path) -> None:
    result = run_module(
        "rag_solution.cli.main",
        ["--api-url", logged_in, "--output", "json", "search", "query", COLLECTION_ID, "What is machine learning?"],
        home,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["answer"] == "Grounded answer for What is machine learning?"
    assert payload["sources"][0]["document_name"] == "ml-notes.txt"
    assert SearchAPI.last_search["question"] == "What is machine learning?"
    assert SearchAPI.last_search["collection_id"] == COLLECTION_ID
    assert SearchAPI.last_search["user_id"] == USER_ID
    assert SearchAPI.last_search["config_metadata"]["max_chunks"] == 5


def test_search_query_honors_max_chunks(logged_in: str, home: Path) -> None:
    result = run_module(
        "rag_solution.cli.main",
        [
            "--api-url",
            logged_in,
            "--output",
            "json",
            "search",
            "query",
            COLLECTION_ID,
            "chunk limit",
            "--max-chunks",
            "2",
        ],
        home,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert SearchAPI.last_search["config_metadata"]["max_chunks"] == 2


def test_rag_search_entry_point_prints_answer(logged_in: str, home: Path) -> None:
    result = run_module(
        "rag_solution.cli.search_cli",
        ["--api-url", logged_in, "--collection", COLLECTION_ID, "--output", "json", "What is RAG?"],
        home,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["answer"] == "Grounded answer for What is RAG?"


def test_search_query_missing_arguments_exits_2(home: Path) -> None:
    result = run_module("rag_solution.cli.main", ["search", "query"], home)
    assert result.returncode == 2
    assert "required" in result.stderr


def test_search_query_api_404_exits_1(logged_in: str, home: Path) -> None:
    SearchAPI.status_overrides["/api/search"] = 404
    result = run_module(
        "rag_solution.cli.main",
        ["--api-url", logged_in, "search", "query", COLLECTION_ID, "missing"],
        home,
    )
    assert result.returncode == 1
    assert "Error" in result.stdout or "Error" in result.stderr


def test_search_query_api_401_fails(logged_in: str, home: Path) -> None:
    SearchAPI.status_overrides["/api/auth/me"] = 401
    result = run_module(
        "rag_solution.cli.main",
        ["--api-url", logged_in, "search", "query", COLLECTION_ID, "auth"],
        home,
    )
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "Error" in combined or "Authentication" in combined


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1077 unauthenticated search exits 1, contract exit code is 2")
def test_search_query_requires_login_exit_2(api_url: str, home: Path) -> None:
    result = run_module(
        "rag_solution.cli.main",
        ["--api-url", api_url, "search", "query", COLLECTION_ID, "What is machine learning?"],
        home,
    )
    assert result.returncode == 2
    assert "Authentication required" in result.stdout + result.stderr


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1077 backend-down search exits 1, contract exit code is 3")
def test_search_query_backend_down_exit_3(home: Path) -> None:
    login = run_module("rag_solution.cli.main", ["--api-url", "http://127.0.0.1:9", "auth", "set-token", TOKEN], home)
    assert login.returncode != 0
    result = run_module(
        "rag_solution.cli.main",
        ["--api-url", "http://127.0.0.1:9", "--timeout", "1", "search", "query", COLLECTION_ID, "down"],
        home,
    )
    assert result.returncode == 3
    assert "Error" in result.stdout + result.stderr


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1074 search explain posts /api/search/explain, which the backend does not serve")
def test_search_explain_returns_explanation(logged_in: str, home: Path) -> None:
    result = run_module(
        "rag_solution.cli.main",
        ["--api-url", logged_in, "--output", "json", "search", "explain", COLLECTION_ID, "What is machine learning?"],
        home,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert "Explained" in payload["explanation"]
