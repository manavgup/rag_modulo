"""Undispatched CLI methods that the spec does not describe are deleted."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SOURCE = Path(__file__).resolve().parents[3] / "backend/rag_solution/cli/commands/pipelines.py"


def test_undispatched_methods_are_deleted() -> None:
    source = SOURCE.read_text(encoding="utf-8")
    assert "def batch_test_pipelines(" not in source
    assert "def clone_pipeline(" not in source
    assert "def export_pipeline_config(" not in source
    assert "def get_pipeline_performance(" not in source
    assert "def get_pipeline_templates(" not in source
    assert "def get_pipeline_usage(" not in source
    assert "def import_pipeline_config(" not in source
