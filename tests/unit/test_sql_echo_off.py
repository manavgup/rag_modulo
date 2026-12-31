"""Issue #469: SQLAlchemy echo stays off outside pytest and search logs stay free of SQL."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.unit.spec.behavioral_search import QUESTION_2024
from tests.unit.spec.behavioral_search import search_harness as _search_harness

pytestmark = pytest.mark.unit

search_harness = _search_harness

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"

_PRODUCTION_ENGINE_PROBE = """
import os
os.environ.pop("PYTEST_CURRENT_TEST", None)

from rag_solution.file_management.database import create_session_factory, engine

assert engine.echo is False, engine.echo
session = create_session_factory()()
assert session.get_bind().echo is False, session.get_bind().echo
session.close()
print("ECHO_OFF")
"""


def test_production_engines_are_created_with_echo_off() -> None:
    env = os.environ.copy()
    env.pop("PYTEST_CURRENT_TEST", None)
    env["PYTHONPATH"] = str(BACKEND)
    env.setdefault("TESTING", "true")
    env.setdefault("SKIP_AUTH", "true")
    result = subprocess.run(
        [sys.executable, "-c", _PRODUCTION_ENGINE_PROBE],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ECHO_OFF" in result.stdout


def test_search_request_emits_no_sql_logs(search_harness, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    response = search_harness.search(QUESTION_2024)
    assert response.status_code == 200, response.text
    sql_lines = [
        record.getMessage()
        for record in caplog.records
        if "SELECT" in record.getMessage() or "pg_catalog" in record.getMessage()
    ]
    assert sql_lines == []
