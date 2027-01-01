"""WatsonX generation provider module must be gone."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
PROVIDER = ROOT / "backend" / "rag_solution" / "generation" / "providers" / "watsonx.py"
INIT = ROOT / "backend" / "rag_solution" / "generation" / "providers" / "__init__.py"


def test_watsonx_provider_module_removed() -> None:
    assert not PROVIDER.exists()


def test_providers_package_does_not_register_watsonx() -> None:
    text = INIT.read_text(encoding="utf-8")
    assert "watsonx" not in text.lower()
    assert "OpenAILLM" in text
    assert "AnthropicLLM" in text
