"""Epic #1051 item 5: one LLMProviderFactory construction at startup."""

import pytest

from .ast_scan import factory_constructors

pytestmark = pytest.mark.unit


@pytest.mark.xfail(
    strict=True,
    reason="epic #1051 item 5: LLMProviderFactory is constructed in many places; see docs/specs/request-query-target.md",
)
def test_llm_provider_factory_constructed_once_at_startup() -> None:
    hits = factory_constructors()
    assert len(hits) == 1, hits
    assert hits[0].startswith("backend/main.py:"), hits
