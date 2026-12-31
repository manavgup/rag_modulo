"""Collection CLI contract tests against a real local HTTP backend."""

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
COLLECTION_ID = "22222222-2222-2222-2222-222222222222"
COLLECTION = {"id": COLLECTION_ID, "name": "cli-live-ml", "status": "created", "is_private": False}


class CollectionAPI(BaseHTTPRequestHandler):
    status_overrides: ClassVar[dict[str, int]] = {}
    last_query: ClassVar[str] = ""
    last_create: ClassVar[dict[str, Any]] = {}
    last_auth: ClassVar[str] = ""
    list_payload: ClassVar[Any] = [COLLECTION]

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
        type(self).last_query = parsed.query
        if parsed.path in self.status_overrides:
            self._send(self.status_overrides[parsed.path], {"detail": "forced", "error": "forced"})
            return
        if parsed.path == "/api/auth/me":
            self._send(200, {"uuid": "11111111-1111-1111-1111-111111111111", "email": "dev@example.com"})
            return
        if parsed.path == "/api/collections":
            self._send(200, self.list_payload)
            return
        if parsed.path == f"/api/collections/{COLLECTION_ID}":
            self._send(200, COLLECTION)
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if parsed.path in self.status_overrides:
            self._send(self.status_overrides[parsed.path], {"detail": "forced", "error": "forced"})
            return
        if parsed.path == "/api/collections":
            type(self).last_create = payload
            created = dict(COLLECTION)
            created["name"] = payload["name"]
            created["is_private"] = payload.get("is_private", False)
            self._send(200, created)
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})


def run_cli(
    args: list[str], home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    monkeypatch.setenv("HOME", str(home))
    try:
        result = main_cli(args)
        code = result.exit_code
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    captured = capsys.readouterr()
    return code, captured.out + captured.err


@pytest.fixture
def api_url() -> Any:
    CollectionAPI.status_overrides = {}
    CollectionAPI.last_query = ""
    CollectionAPI.last_create = {}
    CollectionAPI.last_auth = ""
    CollectionAPI.list_payload = [COLLECTION]
    server = ThreadingHTTPServer(("127.0.0.1", 0), CollectionAPI)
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


def test_collections_list_prints_collection(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "collections", "list"], tmp_path, monkeypatch, capsys
    )
    assert code == 0, output
    payload = json.loads(output)
    assert payload["total"] == 1
    assert payload["collections"][0]["name"] == "cli-live-ml"
    assert CollectionAPI.last_auth == f"Bearer {TOKEN}"
    assert CollectionAPI.last_query == ""


def test_collections_list_private_filter_is_sent(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "collections", "list", "--private"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert parse_qs(CollectionAPI.last_query).get("private") == ["True"]


def test_collections_list_shared_and_team_filters_are_sent(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "collections", "list", "--shared", "--team", "ml"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    query = parse_qs(CollectionAPI.last_query)
    assert query.get("shared") == ["True"]
    assert query.get("team") == ["ml"]


def test_collections_list_accepts_wrapped_response(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    CollectionAPI.list_payload = {"collections": [COLLECTION], "total": 1}
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "collections", "list"], tmp_path, monkeypatch, capsys
    )
    assert code == 0, output
    payload = json.loads(output)
    assert payload["total"] == 1
    assert payload["collections"][0]["id"] == COLLECTION_ID


def test_collections_create_prints_new_collection(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "collections", "create", "research-notes", "--private"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    payload = json.loads(output)
    assert payload["id"] == COLLECTION_ID
    assert payload["name"] == "research-notes"
    assert CollectionAPI.last_create["name"] == "research-notes"
    assert CollectionAPI.last_create["is_private"] is True


def test_collections_create_defaults_to_shared(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "collections", "create", "open-notes"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert CollectionAPI.last_create["is_private"] is False


def test_collections_missing_subcommand_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["collections"], tmp_path, monkeypatch, capsys)
    assert code != 0
    assert output == "" or "collections" in output.lower() or code in (1, 2)


def test_collections_list_api_404_exits_1(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    CollectionAPI.status_overrides["/api/collections"] = 404
    code, output = run_cli(["--api-url", logged_in, "collections", "list"], tmp_path, monkeypatch, capsys)
    assert code == 1
    assert "Error" in output


def test_collections_create_missing_name_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["collections", "create"], tmp_path, monkeypatch, capsys)
    assert code == 2
    assert "required" in output


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1071 collections show is advertised by --help but main_cli does not dispatch it",
)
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
    payload = json.loads(output)
    assert payload["id"] == COLLECTION_ID
    assert payload["name"] == "cli-live-ml"


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1077 unauthenticated collections list exits 1, contract exit code is 2",
)
def test_collections_list_requires_login_exit_2(
    api_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["--api-url", api_url, "collections", "list"], tmp_path, monkeypatch, capsys)
    assert code == 2
    assert "Authentication required" in output


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1077 backend-down collections list exits 1, contract exit code is 3"
)
def test_collections_list_backend_down_exit_3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_cli(["--api-url", "http://127.0.0.1:9", "auth", "set-token", TOKEN], tmp_path, monkeypatch, capsys)
    code, output = run_cli(
        ["--api-url", "http://127.0.0.1:9", "--timeout", "1", "collections", "list"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 3
    assert "Error" in output
