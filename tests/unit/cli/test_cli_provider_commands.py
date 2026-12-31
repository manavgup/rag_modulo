"""Provider CLI contract tests against a real local HTTP backend."""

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
PROVIDER_ID = "55555555-5555-5555-5555-555555555555"
PROVIDER = {"id": PROVIDER_ID, "name": "local-openai", "provider_type": "openai"}


class ProviderAPI(BaseHTTPRequestHandler):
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
        if path == f"/api/users/{USER_ID}/llm-providers":
            self._send(200, [PROVIDER])
            return
        if path == f"/api/users/{USER_ID}/llm-providers/{PROVIDER_ID}":
            self._send(200, PROVIDER)
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        type(self).last_path = path
        if path == f"/api/users/{USER_ID}/llm-providers":
            self._send(200, PROVIDER)
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_PUT(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        if path == f"/api/users/{USER_ID}/llm-providers/{PROVIDER_ID}":
            self._send(200, PROVIDER)
            return
        self._send(404, {"detail": "Not Found", "error": "Not Found"})

    def do_DELETE(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == f"/api/users/{USER_ID}/llm-providers/{PROVIDER_ID}":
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
    ProviderAPI.last_path = ""
    server = ThreadingHTTPServer(("127.0.0.1", 0), ProviderAPI)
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
    strict=True, reason="bug vs docs/specs/cli.md: #1097 providers list sends the non-UUID id from /api/auth/me"
)
def test_providers_list_uses_uuid(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "providers", "list"], tmp_path, monkeypatch, capsys
    )
    assert code == 0, output
    assert "local-openai" in output
    assert ProviderAPI.last_path == f"/api/users/{USER_ID}/llm-providers"


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1097 providers show sends the non-UUID id from /api/auth/me"
)
def test_providers_show_uses_uuid(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "--output", "json", "providers", "show", PROVIDER_ID],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert json.loads(output)["name"] == "local-openai"


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1097 providers create sends the non-UUID id from /api/auth/me"
)
def test_providers_create_uses_uuid(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        [
            "--api-url",
            logged_in,
            "--output",
            "json",
            "providers",
            "create",
            "local-openai",
            "openai",
            "--model",
            "qwen",
        ],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output
    assert "local-openai" in output


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1097 providers update sends the non-UUID id from /api/auth/me"
)
def test_providers_update_uses_uuid(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "providers", "update", PROVIDER_ID, "--model", "qwen"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output


@pytest.mark.xfail(
    strict=True, reason="bug vs docs/specs/cli.md: #1097 providers test must reach the provider test route"
)
def test_providers_test_succeeds(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "providers", "test", PROVIDER_ID, "--query", "ping"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output


@pytest.mark.xfail(
    strict=True,
    reason="bug vs docs/specs/cli.md: #1097 providers delete calls /api/providers instead of the user provider route",
)
def test_providers_delete_uses_user_route(
    logged_in: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(
        ["--api-url", logged_in, "providers", "delete", PROVIDER_ID, "--force"],
        tmp_path,
        monkeypatch,
        capsys,
    )
    assert code == 0, output


def test_providers_missing_subcommand_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _output = run_cli(["providers"], tmp_path, monkeypatch, capsys)
    assert code != 0


def test_providers_create_missing_type_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run_cli(["providers", "create", "local-openai"], tmp_path, monkeypatch, capsys)
    assert code == 2
    assert "required" in output
