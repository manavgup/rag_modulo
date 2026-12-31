"""WatsonX retirement W2: health check no longer probes WatsonX."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
HEALTH = ROOT / "backend" / "rag_solution" / "router" / "health_router.py"


def test_health_router_has_no_watsonx_check() -> None:
    text = HEALTH.read_text(encoding="utf-8")
    assert "watsonx" not in text.lower()
    assert "ibm_watsonx_ai" not in text
    assert "check_vectordb" in text
    assert "check_datastore" in text
