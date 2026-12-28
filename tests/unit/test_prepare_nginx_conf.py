"""Regression: cloud-e2e nginx rewrite must not duplicate /ws timeouts (#872)."""

from __future__ import annotations

import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
PREPARE_SCRIPT = ROOT / "cloud-e2e/scripts/prepare-nginx-conf.sh"
DEFAULT_CONF = ROOT / "frontend/default.conf"


def _location_body(conf: str, path: str) -> str:
    match = re.search(
        rf"location\s+{re.escape(path)}\s*\{{([\s\S]*?)\n\s*\}}",
        conf,
    )
    assert match is not None, f"location {path} not found in prepared nginx config"
    return match.group(1)


def _directive_values(block: str, directive: str) -> list[str]:
    return re.findall(rf"^\s*{re.escape(directive)}\s+(\S+);", block, flags=re.MULTILINE)


def test_prepare_script_and_default_conf_exist() -> None:
    assert PREPARE_SCRIPT.is_file()
    assert DEFAULT_CONF.is_file()
    assert PREPARE_SCRIPT.stat().st_mode & 0o111, "prepare-nginx-conf.sh must be executable"


def test_run_acceptance_uses_prepare_script_not_global_sed() -> None:
    acceptance = (ROOT / "cloud-e2e/scripts/run-acceptance.sh").read_text()
    assert "prepare-nginx-conf.sh" in acceptance
    # Old global rewrite duplicated /ws timeouts; keep it gone.
    assert "s#proxy_pass http://backend:8000;" not in acceptance


def test_prepare_nginx_conf_injects_api_timeouts_only(tmp_path: Path) -> None:
    output = tmp_path / "nginx.conf"
    result = subprocess.run(
        ["bash", str(PREPARE_SCRIPT), str(DEFAULT_CONF), str(output)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    conf = output.read_text()

    api_block = _location_body(conf, "/api/")
    ws_block = _location_body(conf, "/ws")

    assert _directive_values(api_block, "proxy_read_timeout") == ["300s"]
    assert _directive_values(api_block, "proxy_send_timeout") == ["300s"]
    assert _directive_values(ws_block, "proxy_read_timeout") == ["86400s"]
    assert _directive_values(ws_block, "proxy_send_timeout") == ["86400s"]

    # Zero duplicates of either directive inside any location block.
    for match in re.finditer(r"location\s+[^{]+\{([\s\S]*?)\n\s*\}", conf):
        body = match.group(1)
        assert len(_directive_values(body, "proxy_read_timeout")) <= 1
        assert len(_directive_values(body, "proxy_send_timeout")) <= 1


def test_prepare_nginx_conf_passes_nginx_t_when_available(tmp_path: Path) -> None:
    nginx = shutil.which("nginx")
    if nginx is None:
        pytest.skip("nginx binary not available")

    prepared = tmp_path / "default.conf"
    result = subprocess.run(
        ["bash", str(PREPARE_SCRIPT), str(DEFAULT_CONF), str(prepared)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr

    prefix = tmp_path / "nginx-prefix"
    for sub in ("logs", "conf", "tmp"):
        (prefix / sub).mkdir(parents=True)

    # frontend/default.conf is Docker-oriented: remap host/log paths for unprivileged -t.
    # Structural timeout assertions above already ran against the unmodified rewrite.
    remapped = prepared.read_text()
    remapped = remapped.replace("/var/log/nginx/error.log", str(prefix / "logs" / "error.log"))
    remapped = remapped.replace("/var/log/nginx/access.log", str(prefix / "logs" / "access.log"))
    # Compose DNS name `backend` is not resolvable on CI runners; nginx -t resolves upstreams.
    remapped = remapped.replace("http://backend:8000", "http://127.0.0.1:8000")
    prepared.write_text(remapped)

    main_conf = prefix / "conf" / "nginx.conf"
    # Keep all temp paths under the writable test prefix (Ubuntu nginx defaults
    # to /var/lib/nginx/* which is root-owned).
    main_conf.write_text(
        textwrap.dedent(
            f"""\
            worker_processes 1;
            error_log {prefix / "logs" / "error.log"};
            pid {prefix / "nginx.pid"};
            events {{ worker_connections 16; }}
            http {{
                access_log off;
                client_body_temp_path {prefix / "tmp" / "client_body"};
                proxy_temp_path {prefix / "tmp" / "proxy"};
                fastcgi_temp_path {prefix / "tmp" / "fastcgi"};
                uwsgi_temp_path {prefix / "tmp" / "uwsgi"};
                scgi_temp_path {prefix / "tmp" / "scgi"};
                include {prepared};
            }}
            """
        )
    )

    check = subprocess.run(
        [nginx, "-t", "-p", str(prefix), "-c", str(main_conf)],
        capture_output=True,
        text=True,
        check=False,
    )
    combined = f"{check.stdout}\n{check.stderr}"
    assert check.returncode == 0, combined
    assert "syntax is ok" in combined
    assert "duplicate" not in combined.lower()
