"""Epic #1051 item 6: services do not construct services."""

import pytest

from .ast_scan import service_constructors_in_services, service_constructors_outside_composition_root

pytestmark = pytest.mark.unit


@pytest.mark.xfail(
    strict=True,
    reason="epic #1051 item 6: services still construct services; see docs/specs/request-query-target.md",
)
def test_services_do_not_construct_services() -> None:
    nested = service_constructors_in_services()
    outside = service_constructors_outside_composition_root()
    assert nested == [], nested
    assert outside == [], outside
