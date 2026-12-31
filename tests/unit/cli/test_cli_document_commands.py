"""CLI document commands exercised through the real rag-cli entry point."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from rag_solution.cli.main import main_cli

pytestmark = pytest.mark.unit

TOKEN = "aaa.bbb.ccc"
USER_ID = "11111111-1111-1111-1111-111111111111"
COLLECTION_ID = "22222222-2222-2222-2222-222222222222"
FILE_ID = "33333333-3333-3333-3333-333333333333"


class _DocumentAPI(BaseHTTPRequestHandler):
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
        if path == "/api/auth/me":
            self._send(200, {"uuid": USER_ID, "id": USER_ID, "email": "dev@example.com"})
            return
        self._send(404, {"detail": "Not Found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        if path == f"/api/users/{USER_ID}/files":
            self._send(
                200,
                {
                    "id": FILE_ID,
                    "collection_id": COLLECTION_ID,
                    "filename": "ml-notes.txt",
                    "document_id": "doc-1",
                },
            )
            return
        self._send(404, {"detail": "Not Found"})


@pytest.fixture
def api_url() -> Any:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _DocumentAPI)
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


def test_documents_upload_prints_file_record(
    logged_in: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = tmp_path / "ml-notes.txt"
    document.write_text("Machine learning learns from data.", encoding="utf-8")
    result = main_cli(
        ["--api-url", logged_in, "--output", "json", "documents", "upload", COLLECTION_ID, str(document)]
    )
    captured = capsys.readouterr()
    assert result.exit_code == 0
    payload = json.loads(captured.out)
    assert payload["id"] == FILE_ID
    assert payload["filename"] == "ml-notes.txt"


def test_documents_upload_missing_file(logged_in: str, tmp_path: Path) -> None:
    missing = tmp_path / "missing.txt"
    result = main_cli(["--api-url", logged_in, "documents", "upload", COLLECTION_ID, str(missing)])
    assert result.exit_code == 1
    assert result.error is not None
    assert "File not found" in result.error


def test_documents_list_reports_missing_files_route(logged_in: str) -> None:
    result = main_cli(["--api-url", logged_in, "documents", "list", COLLECTION_ID])
    assert result.exit_code == 1
    assert result.error is not None
