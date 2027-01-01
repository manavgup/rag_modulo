"""Default LLM provider must not be WatsonX."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "backend" / "core" / "config.py"
SEED = ROOT / "backend" / "rag_solution" / "services" / "system_initialization_service.py"


def test_config_default_llm_provider_is_openai() -> None:
    text = CONFIG.read_text(encoding="utf-8")
    assert 'default="watsonx", alias="LLM_PROVIDER"' not in text
    assert 'default="openai", alias="LLM_PROVIDER"' in text


def test_seed_path_does_not_mark_watsonx_default() -> None:
    text = SEED.read_text(encoding="utf-8")
    watsonx_block = text[text.index('configs["watsonx"]') : text.index('local_base_url')]
    assert '"is_default": True' not in watsonx_block
    assert '"is_default": True' in text
