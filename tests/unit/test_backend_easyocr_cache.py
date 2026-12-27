"""Canonical nonroot backend must provide EasyOCR's writable runtime directory."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
CACHE_PATH = "/var/cache/rag-modulo/easyocr"


def test_easyocr_runtime_path_works_without_home(tmp_path: Path) -> None:
    """Exercise the locked EasyOCR Reader directory setup without downloading model weights."""
    dockerfile = (ROOT / "backend/Dockerfile.backend").read_text()
    configured = re.search(r"^ENV EASYOCR_MODULE_PATH=(\S+)$", dockerfile, re.MULTILINE)

    # The canonical backend user has /nonexistent as HOME. A regular file is
    # an equally unusable, deterministic HOME in a host unit test, even as root.
    invalid_home = tmp_path / "unusable-home"
    invalid_home.touch()
    assets = tmp_path / "pinned-ocr-models"
    assets.mkdir()
    assets.chmod(0o555)
    writable_cache = tmp_path / "runtime-cache"
    env = {
        **os.environ,
        "HOME": str(invalid_home),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
    }
    env.pop("EASYOCR_MODULE_PATH", None)
    env.pop("MODULE_PATH", None)
    if configured is not None:
        # Map the configured container directory into this unit test's writable
        # temp directory while leaving the explicitly supplied model directory readonly.
        env["EASYOCR_MODULE_PATH"] = str(writable_cache)

    code = """
from pathlib import Path
import sys
import easyocr

reader = easyocr.Reader(["en"], gpu=False, model_storage_directory=sys.argv[1],
                      detector=False, recognizer=False, download_enabled=False, verbose=False)
assert Path(reader.model_storage_directory) == Path(sys.argv[1])
assert Path(reader.user_network_directory) == Path(sys.argv[2]) / "user_network"
assert Path(reader.user_network_directory).is_dir()
print("EasyOCR runtime directory created without HOME or model downloads")
"""
    result = subprocess.run(
        [sys.executable, "-c", code, str(assets), str(writable_cache)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "EasyOCR runtime directory created without HOME or model downloads" in result.stdout
    assert not list(assets.iterdir())


def test_backend_creates_private_cache_owned_by_nonroot_user() -> None:
    """Verify the real Dockerfile provides exactly the nonroot-owned runtime path."""
    dockerfile = (ROOT / "backend/Dockerfile.backend").read_text()
    creation = f"install -d -o backend -g backend -m 0750 {CACHE_PATH}"
    setting = f"ENV EASYOCR_MODULE_PATH={CACHE_PATH}"
    assert creation in dockerfile
    assert setting in dockerfile
    assert dockerfile.index(creation) < dockerfile.index("USER backend")
    assert dockerfile.index(setting) < dockerfile.index("USER backend")
    assert "useradd --uid 10001 -g backend -M -d /nonexistent backend" in dockerfile
