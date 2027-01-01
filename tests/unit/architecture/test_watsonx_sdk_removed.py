"""The IBM WatsonX SDK must not be a project dependency."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]


def test_pyproject_and_lock_have_no_ibm_watsonx_ai() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    lock = (ROOT / "poetry.lock").read_text(encoding="utf-8")
    assert "ibm-watsonx-ai" not in pyproject
    assert 'name = "ibm-watsonx-ai"' not in lock
