"""Search CLI contract tests against a real local HTTP backend."""

# Expected behavior comes from docs/specs/cli.md.

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest

from rag_solution.cli.main import main_cli
from rag_solution.cli.search_cli import main_search_cli

pytestmark = pytest.mark.unit

TOKEN = "aaa.bbb.ccc"
USER_ID = "11111111-1111-1111-1111-111111111111"
COLLECTION_ID = "22222222-2222-2222-2222-222222222222"


class SearchAPI(BaseHTTPRequestHandler):
    status_overrides: ClassVar[dict[str, int]] = {}
    last_search: ClassVar[dict[str, Any]] = {}
    last_auth: ClassVar[str] = ""
    user_payload: ClassVar[dict[str, Any]] = {"uuid": USER_ID, "id": USER_ID, "email": "dev@example.com"}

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
        type(self).last_auth = self.headers.get("Authorization", "")
        if path in self.status_overrides:
            self._send(self.status_overrides[path], {"detail": "forced", "error": "forced"})
            return
        if path == "/api/auth/me":
            self._send(200, self.user_payload)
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
                },
            )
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


def run_search(
    args: list[str], home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    monkeypatch.setenv("HOME", str(home))
    try:
        code = main_search_cli(args)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    captured = capsys.readouterr()
    return code, captured.out + captured.err


@pytest.fixture
def api_url() -> Any:
    SearchAPI.status_overrides = {}
    SearchAPI.last_search = {}
    SearchAPI.last_auth = ""
    SearchAPI.user_payload = {"uuid": USER_ID, "id": USER_ID, "email": "dev@example.com"}
    server = ThreadingHTTPServer(("127.0.0.1", 0), SearchAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}"
    server.shutdown()
    thread.join(timeout=5)


@pytest.fixture
def logged_in(api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> str:
    code, output = run_cli(["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path, monkeypatch, capsys)
    assert code == 0, output
    return api_url


def test_search_query_prints_grounded_answer(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "search", "query", COLLECTION_ID, "What is machine learning?"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    payload = json.loads(output)
    assert payload["answer"] == "Grounded answer for What is machine learning?"
    assert payload["sources"][0]["document_name"] == "ml-notes.txt"
    assert SearchAPI.last_search["question"] == "What is machine learning?"
    assert SearchAPI.last_search["collection_id"] == COLLECTION_ID
    assert SearchAPI.last_search["user_id"] == USER_ID
    assert SearchAPI.last_search["config_metadata"]["max_chunks"] == 5
    assert SearchAPI.last_auth == f"Bearer {TOKEN}"


def test_search_query_honors_max_chunks(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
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
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert SearchAPI.last_search["config_metadata"]["max_chunks"] == 2


def test_search_query_uses_id_when_uuid_missing(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    SearchAPI.user_payload = {"id": USER_ID, "email": "dev@example.com"}
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "search", "query", COLLECTION_ID, "fallback id"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert SearchAPI.last_search["user_id"] == USER_ID


def test_search_query_table_output_includes_answer(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "search", "query", COLLECTION_ID, "table mode"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert "Grounded answer for table mode" in output


def test_rag_search_prints_answer(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_search(
        ["--api-url", logged_in, "--collection", COLLECTION_ID, "--output", "json", "What is RAG?"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert json.loads(output)["answer"] == "Grounded answer for What is RAG?"


def test_rag_search_table_output_includes_answer(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_search(
        ["--api-url", logged_in, "--collection", COLLECTION_ID, "table rag"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert "Grounded answer for table rag" in output


def test_search_query_missing_arguments_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["search", "query"], tmp_path, monkeypatch, capsys)
    assert code == 2
    assert "required" in output


def test_search_batch_is_not_implemented(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    queries = tmp_path / "queries.json"
    queries.write_text('["one", "two"]', encoding="utf-8")
    code, output = run_cli(
        ["--api-url", logged_in, "search", "batch", COLLECTION_ID, str(queries)],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 1
    assert "not yet implemented" in output.lower() or "Error" in output


def test_search_query_api_404_exits_1(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    SearchAPI.status_overrides["/api/search"] = 404
    code, output = run_cli(
        ["--api-url", logged_in, "search", "query", COLLECTION_ID, "missing"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 1
    assert "Error" in output


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1096 API 403 should exit 5")
def test_search_query_api_403_exits_5(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    SearchAPI.status_overrides["/api/search"] = 403
    code, output = run_cli(
        ["--api-url", logged_in, "search", "query", COLLECTION_ID, "forbidden"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 5
    assert "Error" in output


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1077 API 401 should exit 2")
def test_search_query_api_401_exits_2(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    SearchAPI.status_overrides["/api/auth/me"] = 401
    code, output = run_cli(
        ["--api-url", logged_in, "search", "query", COLLECTION_ID, "auth"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 2
    assert "Error" in output or "Authentication" in output


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1077 unauthenticated search exits 1, contract exit code is 2"
)
def test_search_query_requires_login_exit_2(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", api_url, "search", "query", COLLECTION_ID, "What is machine learning?"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 2
    assert "Authentication required" in output


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1077 backend-down search exits 1, contract exit code is 3"
)
def test_search_query_backend_down_exit_3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", "http://127.0.0.1:9", "--timeout", "1", "search", "query", COLLECTION_ID, "down"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 3
    assert "Error" in output


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1074 search explain posts /api/search/explain, which the backend does not serve",
)
def test_search_explain_returns_explanation(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "search", "explain", COLLECTION_ID, "What is machine learning?"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert "explanation" in json.loads(output)


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1099 rag-search --semantic posts a route the search router does not serve",
)
def test_rag_search_semantic_succeeds(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_search(
        ["--api-url", logged_in, "--collection", COLLECTION_ID, "--semantic", "--output", "json", "semantic"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1099 rag-search --hybrid posts a route the search router does not serve",
)
def test_rag_search_hybrid_succeeds(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_search(
        ["--api-url", logged_in, "--collection", COLLECTION_ID, "--hybrid", "--output", "json", "hybrid"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1099 rag-search --similar-to calls a route the search router does not serve",
)
def test_rag_search_similar_succeeds(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_search(
        ["--api-url", logged_in, "--collection", COLLECTION_ID, "--similar-to", USER_ID, "--output", "json", "similar"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
