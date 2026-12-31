"""Regression tests for INV-01 (ModelProfile budget validation)."""

from __future__ import annotations

import pytest

from core.custom_exceptions import ConfigurationError
from rag_solution.search.model_profile import ModelProfile

pytestmark = pytest.mark.unit


def test_inv01_validate_budget_rejects_negative_and_zero_context() -> None:
    bad = ModelProfile(
        model_id="bad",
        tokenizer_name="wordlevel_whitespace",
        context_tokens=0,
        answer_tokens=-500,
        history_tokens=-100,
        supports_thinking=False,
        thinking_budget_tokens=-10,
    )
    with pytest.raises(ConfigurationError):
        bad.validate_budget()
