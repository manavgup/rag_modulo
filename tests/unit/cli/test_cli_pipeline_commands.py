"""Pipeline CLI contract tests against a real local HTTP backend."""

# Expected behavior comes from docs/specs/cli.md.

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
USER_ID = "11111111-1111-1111-1111-111111111111"
PIPELINE_ID = "44444444-4444-4444-4444-444444444444"
PIPELINE = {"id": PIPELINE_ID, "name": "Default Pipeline"}


class PipelineAPI(BaseHTTPRequestHandler):
    last_path: ClassVar[str] = ""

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
        type(self).last_path = path
        if path == "/api/auth/me":
            self._send(200, {"uuid": USER_ID, "id": "test_user_id", "email": "dev@example.com"})
            return
        if path == f"/api/users/{USER_ID}/pipelines":
            self._send(200, [PIPELINE])
            return
        if path == f"/api/pipelines/{PIPELINE_ID}":
            self._send(200, PIPELINE)
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        type(self).last_path = path
        if path in ("/api/pipelines", f"/api/users/{USER_ID}/pipelines"):
            self._send(200, PIPELINE)
            return
        if path == f"/api/pipelines/{PIPELINE_ID}/test":
            self._send(200, {"status": "success", "answer": "tested"})
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_PUT(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        if path == f"/api/pipelines/{PIPELINE_ID}":
            self._send(200, PIPELINE)
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_DELETE(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == f"/api/pipelines/{PIPELINE_ID}":
            self._send(200, {"deleted": True})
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
    PipelineAPI.last_path = ""
    server = ThreadingHTTPServer(("127.0.0.1", 0), PipelineAPI)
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


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1097 pipelines list sends the non-UUID id from /api/auth/me"
)
def test_pipelines_list_uses_uuid(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "pipelines", "list"], tmp_path, monkeypatch, capsys
    )
    assert code == 0, output
    assert "Default Pipeline" in output
    assert PipelineAPI.last_path == f"/api/users/{USER_ID}/pipelines"


def test_pipelines_show_prints_pipeline(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "pipelines", "show", PIPELINE_ID],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert json.loads(output)["name"] == "Default Pipeline"


def test_pipelines_create_update_delete_and_test(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    create_code, create_output = run_cli(
        ["--api-url", logged_in, "--output", "json", "pipelines", "create", "research"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    update_code, update_output = run_cli(
        ["--api-url", logged_in, "pipelines", "update", PIPELINE_ID, "--provider", USER_ID],
        tmp_path,
        monkeypatch,
        capsys,
    )
    test_code, test_output = run_cli(
        ["--api-url", logged_in, "pipelines", "test", PIPELINE_ID, "What is RAG?"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    delete_code, delete_output = run_cli(
        ["--api-url", logged_in, "pipelines", "delete", PIPELINE_ID, "--force"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert create_code == 0, create_output
    assert update_code == 0, update_output
    assert test_code == 0, test_output
    assert delete_code == 0, delete_output


def test_pipelines_create_invalid_json_exits_1(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "pipelines", "create", "research", "--parameters", "{bad"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 1
    assert output == "" or "Invalid JSON" in output or "Error" in output


def test_pipelines_missing_subcommand_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _output = run_cli(["pipelines"], tmp_path, monkeypatch, capsys)
    assert code != 0
