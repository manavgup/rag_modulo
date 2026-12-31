"""Epic #1051 item 1: SKIP_AUTH search/chat must not load all user templates.

`get_or_create_user` no longer SELECTs every prompt_templates row for the mock
user on each SKIP_AUTH request.
JWT counts stay 10 / 17; SKIP_AUTH drops by 1 (12 → 11 search, 19 → 18 chat).
"""

import pytest

from .conftest import ANSWER, chat, search, start_count, stop_count

pytestmark = pytest.mark.integration

SKIP_AUTH_SEARCH_SQL_BUDGET = 11
SKIP_AUTH_CHAT_SQL_BUDGET = 18


def _all_user_template_selects(statements: list[str]) -> list[str]:
    hits = []
    for statement in statements:
        lowered = statement.lower()
        if "from prompt_templates where" in lowered and "prompt_templates.template_type =" not in lowered:
            hits.append(statement)
    return hits


def test_skip_auth_search_skips_all_templates_check(skip_auth_budget_app, query_counter) -> None:
    client, ids, _db, _captured = skip_auth_budget_app
    warmup = search(client, ids)
    assert warmup.status_code == 200, warmup.text
    start_count(query_counter)
    response = search(client, ids)
    statements = stop_count(query_counter)
    assert response.status_code == 200, response.text
    assert response.json()["answer"] == ANSWER
    assert _all_user_template_selects(statements) == [], statements
    assert len(statements) <= SKIP_AUTH_SEARCH_SQL_BUDGET, f"counted {len(statements)} SQL: {statements}"


def test_skip_auth_chat_skips_all_templates_check(skip_auth_budget_app, query_counter) -> None:
    client, ids, _db, _captured = skip_auth_budget_app
    first = chat(client, ids, "What was Atlas FY2024 net income?")
    assert first.status_code == 201, first.text
    warmup = search(client, ids)
    assert warmup.status_code == 200, warmup.text
    start_count(query_counter)
    response = chat(client, ids, "And the year before?")
    statements = stop_count(query_counter)
    assert response.status_code == 201, response.text
    assert response.json()["content"] == ANSWER
    assert _all_user_template_selects(statements) == [], statements
    assert len(statements) <= SKIP_AUTH_CHAT_SQL_BUDGET, f"counted {len(statements)} SQL: {statements}"
