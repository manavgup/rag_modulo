"""Document CLI contract tests against a real local HTTP backend."""

# Expected behavior comes from docs/specs/cli.md.

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlparse

import pytest

from rag_solution.cli.main import main_cli

pytestmark = pytest.mark.unit

TOKEN = "aaa.bbb.ccc"
USER_ID = "11111111-1111-1111-1111-111111111111"
COLLECTION_ID = "22222222-2222-2222-2222-222222222222"
FILE_ID = "33333333-3333-3333-3333-333333333333"


class DocumentAPI(BaseHTTPRequestHandler):
    status_overrides: ClassVar[dict[str, int]] = {}
    last_upload_query: ClassVar[str] = ""
    last_upload_body: ClassVar[bytes] = b""
    last_auth: ClassVar[str] = ""
    last_delete: ClassVar[str] = ""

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
        parsed = urlparse(self.path)
        type(self).last_auth = self.headers.get("Authorization", "")
        if parsed.path in self.status_overrides:
            self._send(self.status_overrides[parsed.path], {"detail": "forced", "error": "forced"})
            return
        if parsed.path == "/api/auth/me":
            self._send(200, {"uuid": USER_ID, "id": USER_ID, "email": "dev@example.com"})
            return
        if parsed.path == f"/api/collections/{COLLECTION_ID}/files":
            self._send(200, [{"id": FILE_ID, "filename": "ml-notes.txt"}])
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        if parsed.path in self.status_overrides:
            self._send(self.status_overrides[parsed.path], {"detail": "forced", "error": "forced"})
            return
        if parsed.path == f"/api/users/{USER_ID}/files":
            type(self).last_upload_query = parsed.query
            type(self).last_upload_body = body
            self._send(200, {"id": FILE_ID, "collection_id": COLLECTION_ID, "filename": "ml-notes.txt"})
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        type(self).last_delete = parsed.path
        if parsed.path == f"/api/users/{USER_ID}/files/{FILE_ID}":
            self._send(200, {"deleted": True, "id": FILE_ID})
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


@pytest.fixture
def api_url() -> Any:
    DocumentAPI.status_overrides = {}
    DocumentAPI.last_upload_query = ""
    DocumentAPI.last_upload_body = b""
    DocumentAPI.last_auth = ""
    DocumentAPI.last_delete = ""
    server = ThreadingHTTPServer(("127.0.0.1", 0), DocumentAPI)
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


def test_documents_upload_prints_file_record(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    document = tmp_path / "ml-notes.txt"
    document.write_text("Machine learning learns from data.", encoding="utf-8")
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "documents", "upload", COLLECTION_ID, str(document)],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    payload = json.loads(output)
    assert payload["id"] == FILE_ID
    assert payload["filename"] == "ml-notes.txt"
    assert parse_qs(DocumentAPI.last_upload_query)["collection_id"] == [COLLECTION_ID]
    assert b"ml-notes.txt" in DocumentAPI.last_upload_body
    assert DocumentAPI.last_auth == f"Bearer {TOKEN}"


def test_documents_upload_missing_file_exits_1(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "documents", "upload", COLLECTION_ID, str(tmp_path / "missing.txt")],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 1
    assert "File not found" in output


def test_documents_upload_missing_arguments_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["documents", "upload"], tmp_path, monkeypatch, capsys)
    assert code == 2
    assert "required" in output


def test_documents_upload_api_404_exits_1(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    DocumentAPI.status_overrides[f"/api/users/{USER_ID}/files"] = 404
    document = tmp_path / "ml-notes.txt"
    document.write_text("notes", encoding="utf-8")
    code, output = run_cli(
        ["--api-url", logged_in, "documents", "upload", COLLECTION_ID, str(document)],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 1
    assert "Error" in output


def test_documents_batch_upload_is_not_implemented(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "documents", "batch-upload", COLLECTION_ID],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 1
    assert "not yet implemented" in output.lower() or "Error" in output


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1096 API 403 should exit 5")
def test_documents_upload_api_403_exits_5(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    DocumentAPI.status_overrides[f"/api/users/{USER_ID}/files"] = 403
    document = tmp_path / "ml-notes.txt"
    document.write_text("notes", encoding="utf-8")
    code, output = run_cli(
        ["--api-url", logged_in, "documents", "upload", COLLECTION_ID, str(document)],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 5
    assert "Error" in output


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1072 documents list calls GET /api/files instead of the collection files route",
)
def test_documents_list_prints_collection_files(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "documents", "list", COLLECTION_ID],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert "ml-notes.txt" in output


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1072 documents show calls GET /api/files/{id}, which is not a backend route",
)
def test_documents_show_prints_document(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "documents", "show", FILE_ID],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert FILE_ID in output or "ml-notes.txt" in output


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1095 documents delete calls DELETE /api/files/{id} instead of the user file route",
)
def test_documents_delete_removes_file(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "documents", "delete", FILE_ID, "--force"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert DocumentAPI.last_delete == f"/api/users/{USER_ID}/files/{FILE_ID}"


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1077 unauthenticated document upload exits 1, contract exit code is 2",
)
def test_documents_upload_requires_login_exit_2(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    document = tmp_path / "ml-notes.txt"
    document.write_text("notes", encoding="utf-8")
    code, output = run_cli(
        ["--api-url", api_url, "documents", "upload", COLLECTION_ID, str(document)],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 2
    assert "Authentication required" in output


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1077 backend-down document upload exits 1, contract exit code is 3"
)
def test_documents_upload_backend_down_exit_3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    document = tmp_path / "ml-notes.txt"
    document.write_text("notes", encoding="utf-8")
    code, output = run_cli(
        ["--api-url", "http://127.0.0.1:9", "--timeout", "1", "documents", "upload", COLLECTION_ID, str(document)],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 3
    assert "Error" in output
