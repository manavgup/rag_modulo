"""Undispatched CLI methods that the spec does not describe are deleted."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SOURCE = Path(__file__).resolve().parents[3] / "backend/rag_solution/cli/commands/providers.py"


def test_undispatched_methods_are_deleted() -> None:
    source = SOURCE.read_text(encoding="utf-8")
    assert "def batch_test_providers(" not in source
    assert "def export_provider_config(" not in source
    assert "def get_provider_models(" not in source
    assert "def get_provider_usage(" not in source
    assert "def import_provider_config(" not in source
