"""Document CLI contract tests against a real local HTTP backend."""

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
FILE_ID = "33333333-3333-3333-3333-333333333333"
REPO = Path(__file__).resolve().parents[3]


class DocumentAPI(BaseHTTPRequestHandler):
    status_overrides: dict[str, int] = {}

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
        if path in self.status_overrides:
            self._send(self.status_overrides[path], {"detail": "forced", "error": "forced"})
            return
        if path == "/api/auth/me":
            self._send(200, {"uuid": USER_ID, "id": USER_ID, "email": "dev@example.com"})
            return
        if path == f"/api/collections/{COLLECTION_ID}/files":
            self._send(200, ["ml-notes.txt"])
            return
        if path == f"/api/collections/{COLLECTION_ID}/files/ml-notes.txt":
            self._send(200, {"id": FILE_ID, "filename": "ml-notes.txt", "collection_id": COLLECTION_ID})
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        if path in self.status_overrides:
            self._send(self.status_overrides[path], {"detail": "forced", "error": "forced"})
            return
        if path == f"/api/users/{USER_ID}/files":
            self._send(200, {"id": FILE_ID, "collection_id": COLLECTION_ID, "filename": "ml-notes.txt"})
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})


def run_cli(args: list[str], home: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["PYTHONPATH"] = str(REPO / "backend")
    return subprocess.run(
        [sys.executable, "-m", "rag_solution.cli.main", *args],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )


@pytest.fixture
def api_url() -> Any:
    DocumentAPI.status_overrides = {}
    server = ThreadingHTTPServer(("127.0.0.1", 0), DocumentAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}"
    server.shutdown()
    thread.join(timeout=5)


@pytest.fixture
def logged_in(api_url: str, tmp_path: Path) -> str:
    result = run_cli(["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    return api_url


def test_documents_upload_prints_file_record(logged_in: str, tmp_path: Path) -> None:
    document = tmp_path / "ml-notes.txt"
    document.write_text("Machine learning learns from data.", encoding="utf-8")
    result = run_cli(
        ["--api-url", logged_in, "--output", "json", "documents", "upload", COLLECTION_ID, str(document)],
        tmp_path,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["id"] == FILE_ID
    assert payload["filename"] == "ml-notes.txt"


def test_documents_upload_missing_file_exits_1(logged_in: str, tmp_path: Path) -> None:
    result = run_cli(
        ["--api-url", logged_in, "documents", "upload", COLLECTION_ID, str(tmp_path / "missing.txt")],
        tmp_path,
    )
    assert result.returncode == 1
    assert "File not found" in result.stdout + result.stderr


def test_documents_upload_missing_arguments_exits_2(tmp_path: Path) -> None:
    result = run_cli(["documents", "upload"], tmp_path)
    assert result.returncode == 2
    assert "required" in result.stderr


def test_documents_upload_api_403_exits_1(logged_in: str, tmp_path: Path) -> None:
    DocumentAPI.status_overrides[f"/api/users/{USER_ID}/files"] = 403
    document = tmp_path / "ml-notes.txt"
    document.write_text("notes", encoding="utf-8")
    result = run_cli(["--api-url", logged_in, "documents", "upload", COLLECTION_ID, str(document)], tmp_path)
    assert result.returncode == 1
    assert "Error" in result.stdout + result.stderr


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1072 documents list calls GET /api/files instead of the collection files route")
def test_documents_list_prints_collection_files(logged_in: str, tmp_path: Path) -> None:
    result = run_cli(["--api-url", logged_in, "--output", "json", "documents", "list", COLLECTION_ID], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ml-notes.txt" in result.stdout


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1072 documents show calls GET /api/files/{id}, which is not a backend route")
def test_documents_show_prints_document(logged_in: str, tmp_path: Path) -> None:
    result = run_cli(["--api-url", logged_in, "--output", "json", "documents", "show", FILE_ID], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert FILE_ID in result.stdout or "ml-notes.txt" in result.stdout


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1077 unauthenticated document upload exits 1, contract exit code is 2")
def test_documents_upload_requires_login_exit_2(api_url: str, tmp_path: Path) -> None:
    document = tmp_path / "ml-notes.txt"
    document.write_text("notes", encoding="utf-8")
    result = run_cli(["--api-url", api_url, "documents", "upload", COLLECTION_ID, str(document)], tmp_path)
    assert result.returncode == 2
    assert "Authentication required" in result.stdout + result.stderr


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1077 backend-down document upload exits 1, contract exit code is 3")
def test_documents_upload_backend_down_exit_3(tmp_path: Path) -> None:
    document = tmp_path / "ml-notes.txt"
    document.write_text("notes", encoding="utf-8")
    result = run_cli(
        ["--api-url", "http://127.0.0.1:9", "--timeout", "1", "documents", "upload", COLLECTION_ID, str(document)],
        tmp_path,
    )
    assert result.returncode == 3
