"""Collections show, update, delete, and share dispatch from docs/specs/cli.md."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest

from rag_solution.cli.main import main_cli

pytestmark = pytest.mark.unit

TOKEN = "aaa.bbb.ccc"
COLLECTION_ID = "22222222-2222-2222-2222-222222222222"
COLLECTION = {"id": COLLECTION_ID, "name": "cli-live-ml", "status": "created"}


class CollectionAPI(BaseHTTPRequestHandler):
    last_share: ClassVar[dict[str, Any]] = {}

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send(self, code: int, payload: dict[str, Any] | None) -> None:
        body = b"" if payload is None else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/api/auth/me":
            self._send(200, {"uuid": "11111111-1111-1111-1111-111111111111", "email": "dev@example.com"})
            return
        if path == f"/api/collections/{COLLECTION_ID}":
            self._send(200, COLLECTION)
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_PUT(self) -> None:
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_DELETE(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == f"/api/collections/{COLLECTION_ID}":
            self._send(204, None)
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if path == f"/api/collections/{COLLECTION_ID}/share":
            type(self).last_share = payload
            self._send(200, {"shared": True, "user_email": payload.get("user_email")})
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
def logged_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Any:
    CollectionAPI.last_share = {}
    server = ThreadingHTTPServer(("127.0.0.1", 0), CollectionAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    api_url = f"http://{host}:{port}"
    code, output = run_cli(["--api-url", api_url, "auth", "set-token", TOKEN], tmp_path, monkeypatch, capsys)
    assert code == 0, output
    yield api_url
    server.shutdown()
    thread.join(timeout=5)


def test_collections_show_prints_collection(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "collections", "show", COLLECTION_ID],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert json.loads(output)["id"] == COLLECTION_ID


def test_collections_show_unknown_id_exits_1(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "collections", "show", "33333333-3333-3333-3333-333333333333"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 1
    assert "Error" in output


def test_collections_update_is_dispatched_and_cannot_succeed_without_route(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "collections", "update", COLLECTION_ID, "--name", "renamed"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 1
    assert "Unknown collections command" not in output


def test_collections_delete_exits_0(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "collections", "delete", COLLECTION_ID, "--force"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output


def test_collections_share_exits_0(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "collections", "share", COLLECTION_ID, "--users", "reader@example.com"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert CollectionAPI.last_share["user_email"] == "reader@example.com"
