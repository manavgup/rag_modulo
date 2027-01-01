"""Active provider docs must not present WatsonX as a supported provider."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
DOCS = [
    ROOT / "docs" / "features" / "llm-integration.md",
    ROOT / "docs" / "api" / "provider_configuration.md",
    ROOT / "docs" / "configuration.md",
    ROOT / "docs" / "deployment" / "environment-variables.md",
]


def test_active_provider_docs_do_not_present_watsonx() -> None:
    hits: list[str] = []
    for path in DOCS:
        if "watsonx" in path.read_text(encoding="utf-8").lower():
            hits.append(str(path.relative_to(ROOT)))
    assert hits == []
