"""Canonical backend image must use the exact production dependency lock."""

import os
import shutil
import tomllib
from pathlib import Path

import pytest
from packaging.markers import default_environment

from scripts.verify_backend_lock import expected_main_packages, verify_versions
from tests.test_makefile_targets_direct import DirectMakefileTester

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def lock() -> dict:
    return tomllib.loads((ROOT / "poetry.lock").read_text())


def test_canonical_image_has_single_frozen_dependency_install() -> None:
    dockerfile = (ROOT / "backend/Dockerfile.backend").read_text()
    assert "POETRY_VERSION=2.5.3" in dockerfile
    assert "POETRY_INSTALLER_RE_RESOLVE=false" in dockerfile
    assert "COPY pyproject.toml poetry.lock README.md ./" in dockerfile
    assert "poetry check --lock &&" in dockerfile
    assert "poetry sync --only main --no-root" in dockerfile
    assert "COPY --from=builder /opt/rag-venv /opt/rag-venv" in dockerfile
    assert 'VIRTUAL_ENV="/opt/rag-venv"' in dockerfile
    assert 'test "$(poetry env info --path)" = "$VIRTUAL_ENV"' in dockerfile
    assert 'PATH="$VIRTUAL_ENV/bin:$PATH"' in dockerfile
    # Development Compose mounts ./backend over /app; the environment must
    # survive that mount instead of hiding uvicorn as the hosted failure did.
    assert "./backend:/app" in (ROOT / "docker-compose.dev.yml").read_text()
    assert "python verify_backend_lock.py poetry.lock" in dockerfile
    assert "pip install" not in dockerfile
    assert "pip check" in dockerfile
    assert '"*.egg-info"' not in dockerfile


def test_minimal_makefile_fixture_contains_new_canonical_build_inputs() -> None:
    """Check the actual hosted Makefile test fixture without invoking Docker."""
    tester = DirectMakefileTester()
    try:
        tester.setup_test_environment()
        for relative in ("README.md", "scripts/verify_backend_lock.py"):
            staged = tester.test_dir / relative
            assert staged.read_bytes() == (ROOT / relative).read_bytes(), relative
    finally:
        # This test never starts Docker. Do not invoke the legacy helper's
        # Compose cleanup; remove only its own temporary copy.
        os.chdir(tester.original_cwd)
        if tester.test_dir:
            shutil.rmtree(tester.test_dir)


@pytest.mark.parametrize(
    ("system", "machine", "sys_platform", "os_name", "cpu"),
    [
        ("Linux", "x86_64", "linux", "posix", True),
        ("Linux", "aarch64", "linux", "posix", False),
        ("Darwin", "arm64", "darwin", "posix", False),
        ("Windows", "AMD64", "win32", "nt", False),
    ],
)
def test_locked_platform_selection(
    lock: dict, system: str, machine: str, sys_platform: str, os_name: str, cpu: bool
) -> None:
    env = {
        **default_environment(),
        "platform_system": system,
        "platform_machine": machine,
        "sys_platform": sys_platform,
        "os_name": os_name,
    }
    packages = expected_main_packages(lock, env)
    assert packages["torch"].endswith("+cpu") == cpu
    assert packages["torchvision"].endswith("+cpu") == cpu
    assert "pytest" not in packages and "ruff" not in packages
    assert "pillow" in packages and "transformers" in packages
    assert ("pywin32" in packages) == (system == "Windows")


def test_actual_hosted_sqlalchemy_drift_is_rejected(lock: dict) -> None:
    expected = expected_main_packages(lock, default_environment())
    assert expected["sqlalchemy"] == "2.1.10"
    assert expected["psycopg2-binary"] == "2.9.13"
    with pytest.raises(ValueError, match=r"sqlalchemy: expected 2\.1\.10, installed 2\.0\.36"):
        verify_versions(expected, {**expected, "sqlalchemy": "2.0.36"})


def test_unlocked_runtime_package_and_missing_dependency_rejected(lock: dict) -> None:
    expected = expected_main_packages(lock, default_environment())
    with pytest.raises(ValueError, match=r"extra=\[.psycopg.\]"):
        verify_versions(expected, {**expected, "psycopg": "3.3.0"})
    with pytest.raises(ValueError, match=r"missing=\[.pillow.\]"):
        verify_versions(expected, {k: v for k, v in expected.items() if k != "pillow"})


def test_exact_lock_with_venv_bootstrap_is_accepted(lock: dict) -> None:
    expected = expected_main_packages(lock, default_environment())
    verify_versions(expected, {**expected, "pip": "26.0"})
