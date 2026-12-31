"""Acceptance: request SQL budget in docs/specs/request-query-target.md.

Real Postgres. Production JWT (SKIP_AUTH off). SQLAlchemy counts statements.
Budget tests are strict xfail until the follow-up implementation PRs land.
"""

import pytest

from rag_solution.models.conversation import ConversationMessage
from rag_solution.models.prompt_template import PromptTemplate

from .conftest import ANSWER, UPDATED_TEMPLATE_MARK, chat, search, start_count, stop_count

pytestmark = pytest.mark.integration

SEARCH_SQL_BUDGET = 2
SEARCH_COLD_SQL_BUDGET = 3
CHAT_SQL_BUDGET = 4
DENIED_SQL_BUDGET = 2
# Epic #1051 item 2: drop LLMParameters.user selectin (-1 search / -1 chat).
SEARCH_AFTER_SELECTIN_BUDGET = 9
CHAT_AFTER_SELECTIN_BUDGET = 16
SPEC = "docs/specs/request-query-target.md"

BUDGET_XFAIL = pytest.mark.xfail(
    strict=True,
    reason=f"Budget not implemented yet; see {SPEC}",
)


def test_jwt_search_returns_answer(budget_app) -> None:
    client, ids, _db, captured = budget_app
    response = search(client, ids)
    assert response.status_code == 200, response.text
    assert response.json()["answer"] == ANSWER
    assert captured["retrieve_calls"] == 1


def test_search_denies_non_member_with_same_budget(budget_app, query_counter) -> None:
    client, ids, _db, captured = budget_app
    start_count(query_counter)
    response = search(client, ids, headers=ids["other_headers"])
    statements = stop_count(query_counter)
    assert response.status_code in (403, 404), response.text
    assert captured["retrieve_calls"] == 0
    assert len(statements) <= DENIED_SQL_BUDGET, statements


def test_chat_denies_non_owner(budget_app, query_counter) -> None:
    client, ids, db, captured = budget_app
    before = db.query(ConversationMessage).count()
    start_count(query_counter)
    response = chat(client, ids, "What was Atlas FY2024 net income?", headers=ids["other_headers"])
    statements = stop_count(query_counter)
    assert response.status_code in (403, 404), response.text
    assert captured["retrieve_calls"] == 0
    assert db.query(ConversationMessage).count() == before
    assert len(statements) <= DENIED_SQL_BUDGET, statements


def test_settings_update_is_used_on_next_search(budget_app) -> None:
    client, ids, db, captured = budget_app
    first = search(client, ids)
    assert first.status_code == 200, first.text
    template = db.query(PromptTemplate).filter(PromptTemplate.id == ids["rag_template_id"]).one()
    update = client.put(
        f"/api/users/{ids['user_id']}/prompt-templates/{ids['rag_template_id']}",
        json={
            "name": template.name,
            "user_id": str(ids["user_id"]),
            "template_type": "RAG_QUERY",
            "template_format": f"{UPDATED_TEMPLATE_MARK}\nEVIDENCE:\n{{context}}\nQUESTION:\n{{question}}",
            "input_variables": {"context": "str", "question": "str"},
            "is_default": True,
        },
        headers=ids["owner_headers"],
    )
    assert update.status_code == 200, update.text
    captured["prompts"].clear()
    second = search(client, ids)
    assert second.status_code == 200, second.text
    joined = "\n".join(str(prompt) for prompt in captured["prompts"])
    assert UPDATED_TEMPLATE_MARK in joined, captured["prompts"]


def _users_selects(statements: list[str]) -> list[str]:
    return [statement for statement in statements if "from users" in statement.lower()]


def test_search_warm_skips_llm_parameters_user_selectin(budget_app, query_counter) -> None:
    client, ids, _db, _captured = budget_app
    warmup = search(client, ids)
    assert warmup.status_code == 200, warmup.text
    start_count(query_counter)
    response = search(client, ids)
    statements = stop_count(query_counter)
    assert response.status_code == 200, response.text
    assert response.json()["answer"] == ANSWER
    assert _users_selects(statements) == [], statements
    assert len(statements) <= SEARCH_AFTER_SELECTIN_BUDGET, f"counted {len(statements)} SQL: {statements}"


def test_chat_warm_skips_llm_parameters_user_selectin(budget_app, query_counter) -> None:
    client, ids, db, _captured = budget_app
    first = chat(client, ids, "What was Atlas FY2024 net income?")
    assert first.status_code == 201, first.text
    warmup = search(client, ids)
    assert warmup.status_code == 200, warmup.text
    before = db.query(ConversationMessage).count()
    start_count(query_counter)
    response = chat(client, ids, "And the year before?")
    statements = stop_count(query_counter)
    assert response.status_code == 201, response.text
    assert response.json()["content"] == ANSWER
    assert db.query(ConversationMessage).count() == before + 2
    assert _users_selects(statements) == [], statements
    assert len(statements) <= CHAT_AFTER_SELECTIN_BUDGET, f"counted {len(statements)} SQL: {statements}"


@BUDGET_XFAIL
def test_search_warm_query_budget(budget_app, query_counter) -> None:
    client, ids, _db, _captured = budget_app
    warmup = search(client, ids)
    assert warmup.status_code == 200, warmup.text
    start_count(query_counter)
    response = search(client, ids)
    statements = stop_count(query_counter)
    assert response.status_code == 200, response.text
    assert response.json()["answer"] == ANSWER
    assert len(statements) <= SEARCH_SQL_BUDGET, f"counted {len(statements)} SQL: {statements}"


@BUDGET_XFAIL
def test_search_cold_cache_query_budget(budget_app, query_counter) -> None:
    client, ids, _db, _captured = budget_app
    start_count(query_counter)
    response = search(client, ids)
    statements = stop_count(query_counter)
    assert response.status_code == 200, response.text
    assert len(statements) <= SEARCH_COLD_SQL_BUDGET, f"counted {len(statements)} SQL: {statements}"


def _message_selects(statements: list[str]) -> list[str]:
    hits = []
    for statement in statements:
        lowered = statement.lower()
        if lowered.startswith("select") and "from conversation_messages" in lowered:
            hits.append(statement)
    return hits


def test_item3_search_sql_unchanged_without_refresh_reloads(budget_app, query_counter) -> None:
    """Epic #1051 item 3: search has no refresh/expire_on_commit reloads; item 4 warm cache is 4 SQL."""
    client, ids, _db, _captured = budget_app
    warmup = search(client, ids)
    assert warmup.status_code == 200, warmup.text
    start_count(query_counter)
    response = search(client, ids)
    statements = stop_count(query_counter)
    assert response.status_code == 200, response.text
    assert response.json()["answer"] == ANSWER
    assert len(statements) == 4, f"counted {len(statements)} SQL: {statements}"


def test_item3_chat_skips_refresh_and_expire_on_commit_reloads(budget_app, query_counter) -> None:
    """Epic #1051 item 3: drop two refresh SELECTs and the expire_on_commit reload; item 4 warm cache is 8 SQL."""
    client, ids, db, _captured = budget_app
    first = chat(client, ids, "What was Atlas FY2024 net income?")
    assert first.status_code == 201, first.text
    warmup = search(client, ids)
    assert warmup.status_code == 200, warmup.text
    before = db.query(ConversationMessage).count()
    start_count(query_counter)
    response = chat(client, ids, "And the year before?")
    statements = stop_count(query_counter)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["content"] == ANSWER
    assert body["id"]
    assert body["session_id"] == str(ids["session_id"])
    assert body["created_at"]
    assert body["role"] == "assistant"
    assert db.query(ConversationMessage).count() == before + 2
    inserts = [statement for statement in statements if statement.lower().startswith("insert into conversation_messages")]
    assert len(inserts) == 2, statements
    message_selects = _message_selects(statements)
    assert len(message_selects) == 1, message_selects
    assert len(statements) == 8, f"counted {len(statements)} SQL: {statements}"


@BUDGET_XFAIL
def test_chat_warm_query_budget(budget_app, query_counter) -> None:
    client, ids, db, _captured = budget_app
    first = chat(client, ids, "What was Atlas FY2024 net income?")
    assert first.status_code == 201, first.text
    warmup = search(client, ids)
    assert warmup.status_code == 200, warmup.text
    before = db.query(ConversationMessage).count()
    start_count(query_counter)
    response = chat(client, ids, "And the year before?")
    statements = stop_count(query_counter)
    assert response.status_code == 201, response.text
    assert response.json()["content"] == ANSWER
    assert db.query(ConversationMessage).count() == before + 2
    assert len(statements) <= CHAT_SQL_BUDGET, f"counted {len(statements)} SQL: {statements}"
