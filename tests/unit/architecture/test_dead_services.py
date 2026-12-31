"""Epic #1051 item 8: dead services with no production callers are deleted."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
SERVICES = ROOT / "backend" / "rag_solution" / "services"


@pytest.mark.xfail(
    strict=True,
    reason="epic #1051 item 8: dead services still exist; see docs/specs/request-query-target.md",
)
def test_dead_services_deleted() -> None:
    assert not (SERVICES / "output_validator_service.py").exists()
    assert not (SERVICES / "user_collection_interaction_service.py").exists()
