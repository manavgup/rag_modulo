"""Runtime architecture acceptance for docs/specs/request-query-target.md."""

import pytest
from sqlalchemy import text

from rag_solution.models.prompt_template import PromptTemplate

from .conftest import ANSWER, UPDATED_TEMPLATE_MARK, postgres_url, search, start_count, stop_count

pytestmark = pytest.mark.integration

CONFIG_TABLES = (
    "pipeline_configs",
    "llm_providers",
    "llm_models",
    "llm_parameters",
    "prompt_templates",
    "users",
)


def _config_selects(statements: list[str]) -> list[str]:
    hits = []
    for statement in statements:
        lowered = statement.lower()
        if not lowered.startswith("select"):
            continue
        if any(f"from {table}" in lowered or f"join {table}" in lowered for table in CONFIG_TABLES):
            hits.append(statement)
    return hits


def _auth_selects(statements: list[str]) -> list[str]:
    hits = []
    for statement in statements:
        lowered = statement.lower()
        if "from collections" in lowered or "from user_collection" in lowered or "join user_collection" in lowered:
            hits.append(statement)
    return hits


@pytest.mark.xfail(
    strict=True,
    reason="epic #1051 item 5: factory is not process-level; see docs/specs/request-query-target.md",
)
def test_two_requests_reuse_same_provider_factory(budget_app) -> None:
    from rag_solution.generation.providers.factory import get_llm_provider_factory

    client, ids, _db, _captured = budget_app
    first = search(client, ids)
    assert first.status_code == 200, first.text
    factory_a = get_llm_provider_factory()
    second = search(client, ids)
    assert second.status_code == 200, second.text
    factory_b = get_llm_provider_factory()
    assert factory_a is factory_b


@pytest.mark.xfail(
    strict=True,
    reason="epic #1051 item 4: UserSearchConfigStore is not process-level; see docs/specs/request-query-target.md",
)
def test_config_store_is_same_instance_across_requests(budget_app) -> None:
    from rag_solution.services.user_search_config_store import get_user_search_config_store

    client, ids, _db, _captured = budget_app
    first = search(client, ids)
    assert first.status_code == 200, first.text
    store_a = get_user_search_config_store()
    second = search(client, ids)
    assert second.status_code == 200, second.text
    store_b = get_user_search_config_store()
    assert store_a is store_b


@pytest.mark.xfail(
    strict=True,
    reason="epic #1051 item 4: warm search still reads config tables; see docs/specs/request-query-target.md",
)
def test_warm_search_runs_zero_config_sql(budget_app, query_counter) -> None:
    client, ids, _db, _captured = budget_app
    warmup = search(client, ids)
    assert warmup.status_code == 200, warmup.text
    start_count(query_counter)
    response = search(client, ids)
    statements = stop_count(query_counter)
    assert response.status_code == 200, response.text
    config_sql = _config_selects(statements)
    print(f"config_sql={len(config_sql)}")
    assert config_sql == [], config_sql


@pytest.mark.xfail(
    strict=True,
    reason="epic #1051 item 4: settings write does not invalidate a process store; see docs/specs/request-query-target.md",
)
def test_settings_write_invalidates_config_store(budget_app) -> None:
    from rag_solution.services.user_search_config_store import get_user_search_config_store

    client, ids, db, captured = budget_app
    first = search(client, ids)
    assert first.status_code == 200, first.text
    store = get_user_search_config_store()
    before = store.get(ids["user_id"])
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
    after = store.get(ids["user_id"])
    assert after is not before
    joined = "\n".join(str(prompt) for prompt in captured["prompts"])
    assert UPDATED_TEMPLATE_MARK in joined, captured["prompts"]
    assert second.json()["answer"] == ANSWER


@pytest.mark.xfail(
    strict=True,
    reason="epic #1051 item 4: NOTIFY does not invalidate the config store; see docs/specs/request-query-target.md",
)
def test_notify_from_another_connection_invalidates_store(budget_app) -> None:
    from sqlalchemy import create_engine

    from rag_solution.services.user_search_config_store import get_user_search_config_store

    client, ids, _db, _captured = budget_app
    first = search(client, ids)
    assert first.status_code == 200, first.text
    store = get_user_search_config_store()
    before = store.get(ids["user_id"])
    engine = create_engine(postgres_url())
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_notify('user_config_invalidate', :payload)"), {"payload": str(ids["user_id"])})
        conn.commit()
    engine.dispose()
    store.wait_for_notify()
    after = store.get(ids["user_id"])
    assert after is not before


@pytest.mark.xfail(
    strict=True,
    reason="epic #1051 item 7: search still re-reads collections or membership; see docs/specs/request-query-target.md",
)
def test_search_does_not_reread_collection_or_membership(budget_app, query_counter) -> None:
    client, ids, _db, _captured = budget_app
    warmup = search(client, ids)
    assert warmup.status_code == 200, warmup.text
    start_count(query_counter)
    response = search(client, ids)
    statements = stop_count(query_counter)
    assert response.status_code == 200, response.text
    auth_sql = _auth_selects(statements)
    print(f"collection_or_membership_sql={len(auth_sql)}")
    assert len(auth_sql) == 1, auth_sql
