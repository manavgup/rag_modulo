"""Behavioral proof: read transaction is closed before the model call (B6)."""

from __future__ import annotations

import pytest

from tests.unit.spec.behavioral_search import search_harness as _search_harness

pytestmark = pytest.mark.unit
search_harness = _search_harness


def test_chat_model_call_outside_db_transaction(search_harness):
    h = search_harness
    seen: list[bool] = []

    def generate(*_args, **_kwargs):
        seen.append(bool(h.db.in_transaction()))
        return "Grounded fixture answer."

    h.model.generate_text.side_effect = generate
    h.chat("What was Atlas net income in FY2024?")
    assert seen == [False], f"expected model call outside transaction, got in_transaction={seen}"


def test_search_model_call_outside_db_transaction(search_harness):
    h = search_harness
    seen: list[bool] = []

    def generate(*_args, **_kwargs):
        seen.append(bool(h.db.in_transaction()))
        return "Grounded fixture answer."

    h.model.generate_text.side_effect = generate
    response = h.search("What was Atlas FY2024 net income?", config={"cot_enabled": False})
    assert response.status_code == 200, response.text
    assert seen == [False], f"expected model call outside transaction, got in_transaction={seen}"
