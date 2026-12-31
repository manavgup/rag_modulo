"""CLI output formatting contract tests."""

# Expected behavior comes from docs/specs/cli.md.

from __future__ import annotations

import json

import pytest
from rag_solution.cli.output import (
    OutputFormatter,
    format_json_output,
    format_operation_result,
    format_table_output,
    print_error,
    print_status,
)

pytestmark = pytest.mark.unit


def test_table_output_includes_collection_name() -> None:
    rendered = format_table_output([{"id": "c1", "name": "ml-notes", "status": "completed"}])
    assert "ml-notes" in rendered
    assert "completed" in rendered
    assert "c1" in rendered


def test_table_output_empty_list() -> None:
    formatter = OutputFormatter()
    assert formatter.format_table([]) == "No data to display"


def test_table_output_renders_booleans_and_missing_values() -> None:
    rendered = format_table_output([{"name": "ml-notes", "private": True, "owner": None}])
    assert "ml-notes" in rendered
    assert "✅" in rendered
    assert "-" in rendered


def test_json_output_round_trip() -> None:
    payload = {"answer": "Machine learning learns from data.", "sources": 1}
    rendered = format_json_output(payload)
    assert json.loads(rendered) == payload


def test_yaml_output_contains_keys() -> None:
    formatter = OutputFormatter()
    rendered = formatter.format_yaml({"current_profile": "default"})
    assert "current_profile" in rendered
    assert "default" in rendered


def test_operation_result_includes_counts() -> None:
    rendered = format_operation_result("Upload finished", success_count=2, error_count=1)
    assert "Upload finished" in rendered
    assert "2" in rendered
    assert "1" in rendered


def test_print_status_and_error(capsys: pytest.CaptureFixture[str]) -> None:
    print_status("Token set successfully", "success")
    print_status("Check the backend", "warning")
    print_error("Authentication required", details="token missing")
    captured = capsys.readouterr()
    assert "Token set successfully" in captured.out
    assert "Check the backend" in captured.out
    assert "Authentication required" in captured.out
    assert "token missing" in captured.out
