"""MCP search enrichment config must not imply a live enricher service."""

import importlib

import pytest

from core.config import Settings


@pytest.mark.unit
def test_mcp_enrichment_enabled_setting_removed() -> None:
    """SearchResultEnricher was removed; dead MCP_ENRICHMENT_ENABLED must not remain on Settings."""
    assert "mcp_enrichment_enabled" not in Settings.model_fields


@pytest.mark.unit
def test_search_result_enricher_module_not_importable() -> None:
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("rag_solution.services.search_result_enricher")
