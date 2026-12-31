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
    print_panel,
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


def test_table_output_uses_explicit_headers() -> None:
    formatter = OutputFormatter()
    rendered = formatter.format_table([{"id": "c1", "name": "ml-notes", "status": "completed"}], headers=["name"])
    assert "ml-notes" in rendered
    assert "completed" not in rendered


def test_table_output_renders_booleans_lists_and_missing_values() -> None:
    rendered = format_table_output(
        [{"name": "ml-notes", "private": True, "shared": False, "owner": None, "tags": ["rag"]}]
    )
    assert "ml-notes" in rendered
    assert "✅" in rendered
    assert "❌" in rendered
    assert "-" in rendered
    assert "rag" in rendered


def test_json_output_round_trip() -> None:
    payload = {"answer": "Machine learning learns from data.", "sources": 1}
    rendered = format_json_output(payload)
    assert json.loads(rendered) == payload
    assert "\n" in rendered


def test_yaml_output_contains_keys() -> None:
    formatter = OutputFormatter()
    rendered = formatter.format_yaml({"current_profile": "default"})
    assert "current_profile" in rendered
    assert "default" in rendered


def test_list_output_uses_bullets() -> None:
    formatter = OutputFormatter()
    rendered = formatter.format_list(["ml-notes", "rag"])
    assert "ml-notes" in rendered
    assert "rag" in rendered


def test_operation_result_success_and_mixed_counts() -> None:
    success = format_operation_result("Upload finished", success_count=2, error_count=0)
    mixed = format_operation_result("Upload finished", success_count=2, error_count=1, details={"file": "ml-notes.txt"})
    failed = format_operation_result("Upload failed", success_count=0, error_count=2)
    assert "Upload finished" in success
    assert "✅" in success
    assert "2 successful, 1 errors" in mixed
    assert "ml-notes.txt" in mixed
    assert "❌" in failed
    assert "2 errors occurred" in failed


def test_print_status_and_error(capsys: pytest.CaptureFixture[str]) -> None:
    print_status("Token set successfully", "success")
    print_status("Check the backend", "warning")
    print_status("Plain info", "info")
    print_error("Authentication required", details="token missing")
    captured = capsys.readouterr()
    assert "Token set successfully" in captured.out
    assert "Check the backend" in captured.out
    assert "Plain info" in captured.out
    assert "Authentication required" in captured.out
    assert "token missing" in captured.out


def test_key_value_and_list_formatters() -> None:
    formatter = OutputFormatter()
    rendered = formatter.format_key_value({"is_private": True, "tags": ["rag"], "owner": None, "name": "ml-notes"})
    assert "Is Private: Yes" in rendered
    assert "Tags:" in rendered
    assert "Owner: None" in rendered
    assert formatter.format_list([]) == "No items to display"
    assert "ml-notes" in formatter.format_list(["ml-notes"])
    assert "name: ml-notes" in formatter.format_list([{"name": "ml-notes"}])


def test_print_panel(capsys: pytest.CaptureFixture[str]) -> None:
    print_panel("collection ready", title="Collections")
    captured = capsys.readouterr()
    assert "collection ready" in captured.out
    assert "Collections" in captured.out
