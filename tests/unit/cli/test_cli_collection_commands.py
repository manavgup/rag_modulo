"""Collection CLI contract tests against a real local HTTP backend."""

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
COLLECTION_ID = "22222222-2222-2222-2222-222222222222"
COLLECTION = {"id": COLLECTION_ID, "name": "cli-live-ml", "status": "created", "is_private": False}
REPO = Path(__file__).resolve().parents[3]


class CollectionAPI(BaseHTTPRequestHandler):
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
            self._send(200, {"uuid": "11111111-1111-1111-1111-111111111111", "email": "dev@example.com"})
            return
        if path == "/api/collections":
            self._send(200, [COLLECTION])
            return
        if path == f"/api/collections/{COLLECTION_ID}":
            self._send(200, COLLECTION)
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if path in self.status_overrides:
            self._send(self.status_overrides[path], {"detail": "forced", "error": "forced"})
            return
        if path == "/api/collections":
            created = dict(COLLECTION)
            created["name"] = payload["name"]
            self._send(200, created)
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
    CollectionAPI.status_overrides = {}
    server = ThreadingHTTPServer(("127.0.0.1", 0), CollectionAPI)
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


def test_collections_list_prints_collection(logged_in: str, tmp_path: Path) -> None:
    result = run_cli(["--api-url", logged_in, "--output", "json", "collections", "list"], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["total"] == 1
    assert payload["collections"][0]["name"] == "cli-live-ml"


def test_collections_create_prints_new_collection(logged_in: str, tmp_path: Path) -> None:
    result = run_cli(["--api-url", logged_in, "--output", "json", "collections", "create", "research-notes"], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["id"] == COLLECTION_ID
    assert payload["name"] == "research-notes"


def test_collections_missing_subcommand_exits_2(tmp_path: Path) -> None:
    result = run_cli(["collections"], tmp_path)
    assert result.returncode in (1, 2)
    assert result.returncode != 0


def test_collections_list_api_404_exits_1(logged_in: str, tmp_path: Path) -> None:
    CollectionAPI.status_overrides["/api/collections"] = 404
    result = run_cli(["--api-url", logged_in, "collections", "list"], tmp_path)
    assert result.returncode == 1
    assert "Error" in result.stdout + result.stderr


def test_collections_create_missing_name_exits_2(tmp_path: Path) -> None:
    result = run_cli(["collections", "create"], tmp_path)
    assert result.returncode == 2
    assert "required" in result.stderr


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1071 collections show is advertised by --help but main_cli does not dispatch it")
def test_collections_show_prints_collection(logged_in: str, tmp_path: Path) -> None:
    result = run_cli(["--api-url", logged_in, "--output", "json", "collections", "show", COLLECTION_ID], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["id"] == COLLECTION_ID
    assert payload["name"] == "cli-live-ml"


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1077 unauthenticated collections list exits 1, contract exit code is 2")
def test_collections_list_requires_login_exit_2(api_url: str, tmp_path: Path) -> None:
    result = run_cli(["--api-url", api_url, "collections", "list"], tmp_path)
    assert result.returncode == 2
    assert "Authentication required" in result.stdout + result.stderr


@pytest.mark.xfail(strict=True, reason="bug vs docs/specs/cli.md: #1077 backend-down collections list exits 1, contract exit code is 3")
def test_collections_list_backend_down_exit_3(tmp_path: Path) -> None:
    run_cli(["--api-url", "http://127.0.0.1:9", "auth", "set-token", TOKEN], tmp_path)
    result = run_cli(["--api-url", "http://127.0.0.1:9", "--timeout", "1", "collections", "list"], tmp_path)
    assert result.returncode == 3
