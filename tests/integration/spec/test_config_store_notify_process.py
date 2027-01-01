"""NOTIFY invalidation reaches a second process that holds its own store."""

import multiprocessing
from uuid import UUID

import pytest
from sqlalchemy import text

from .conftest import postgres_url, search

pytestmark = pytest.mark.integration


def _second_process_observes_notify(
    user_id: str,
    ready: multiprocessing.synchronize.Event,
    done: multiprocessing.synchronize.Event,
    result: multiprocessing.Queue,
) -> None:
    from rag_solution.services.user_search_config_store import UserSearchConfigStore

    store = UserSearchConfigStore()
    store.start_listener()
    before = store.get(UUID(user_id))
    ready.set()
    store.wait_for_notify()
    after = store.get(UUID(user_id))
    result.put(before is not None and after is not None and after is not before)
    store.stop_listener()
    done.set()


def test_notify_invalidates_store_in_second_process(budget_app) -> None:
    from sqlalchemy import create_engine

    client, ids, _db, _captured = budget_app
    first = search(client, ids)
    assert first.status_code == 200, first.text

    ready = multiprocessing.Event()
    done = multiprocessing.Event()
    result: multiprocessing.Queue = multiprocessing.Queue()
    worker = multiprocessing.Process(
        target=_second_process_observes_notify,
        args=(str(ids["user_id"]), ready, done, result),
    )
    worker.start()
    assert ready.wait(10)
    engine = create_engine(postgres_url())
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_notify('user_config_invalidate', :payload)"), {"payload": str(ids["user_id"])})
        conn.commit()
    engine.dispose()
    assert done.wait(10)
    worker.join(timeout=5)
    assert result.get(timeout=2) is True
