"""Epic #1051 item 4: ConfigCache is removed."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]


def test_config_cache_module_removed() -> None:
    assert not (ROOT / "backend" / "rag_solution" / "services" / "config_cache.py").exists()
    assert not (ROOT / "tests" / "unit" / "services" / "test_config_cache.py").exists()
