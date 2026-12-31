from pathlib import Path
"""Unit tests for ModelProfile (slice 2a)."""

import pytest

from core.custom_exceptions import ConfigurationError
from rag_solution.search.model_profile import (
    QWEN3_LOCAL_E2E_PROFILE,
    GenerationMode,
    ModelProfile,
    profile_for_runtime,
    question_exceeds_profile_context,
    reserved_output_tokens,
)
from rag_solution.search.tokenizer_loader import WhitespaceWordTokenizer

pytestmark = pytest.mark.unit


def test_qwen3_local_profile_validates() -> None:
    QWEN3_LOCAL_E2E_PROFILE.validate_budget()


def test_validate_budget_rejects_no_chunk_room() -> None:
    profile = ModelProfile(
        model_id="x",
        tokenizer_name="wordlevel_whitespace",
        context_tokens=100,
        answer_tokens=40,
        history_tokens=60,
        supports_thinking=False,
        thinking_budget_tokens=0,
    )
    with pytest.raises(ConfigurationError, match="no room"):
        profile.validate_budget()


def test_thinking_budget_requires_support() -> None:
    profile = ModelProfile(
        model_id="x",
        tokenizer_name="wordlevel_whitespace",
        context_tokens=10_000,
        answer_tokens=100,
        history_tokens=100,
        supports_thinking=False,
        thinking_budget_tokens=50,
    )
    with pytest.raises(ConfigurationError, match="supports_thinking"):
        profile.validate_budget()


def test_question_exceeds_context_with_oversized_input() -> None:
    settings = type("S", (), {"max_context_length": 16_384})()
    profile = profile_for_runtime(settings)
    tokenizer = WhitespaceWordTokenizer()
    huge = "question " * 17_000
    assert question_exceeds_profile_context(profile, tokenizer, huge, GenerationMode.fast)


def test_reserved_output_tokens_deep_without_thinking() -> None:
    profile = QWEN3_LOCAL_E2E_PROFILE.model_copy()
    assert reserved_output_tokens(profile, GenerationMode.deep) == profile.answer_tokens

def test_validate_budget_rejects_negative_and_zero_context() -> None:
    profile = ModelProfile(
        model_id="bad",
        tokenizer_name="wordlevel_whitespace",
        context_tokens=0,
        answer_tokens=-500,
        history_tokens=-100,
        supports_thinking=False,
        thinking_budget_tokens=-10,
    )
    with pytest.raises(ConfigurationError):
        profile.validate_budget()


def test_qwen_profile_default_tokenizer_is_huggingface_id() -> None:
    """Default profile must not hard-code the cloud-e2e-only /models/tokenizer path."""
    settings = type("S", (), {"search_model_profile": "qwen3_local_e2e"})()
    profile = profile_for_runtime(settings)
    assert profile.tokenizer_name == "Qwen/Qwen3-1.7B"
    assert not profile.tokenizer_name.startswith("/models/")


def test_qwen_profile_honors_search_tokenizer_name_override() -> None:
    settings = type(
        "S",
        (),
        {
            "search_model_profile": "qwen3_local_e2e",
            "search_tokenizer_name": "/models/tokenizer",
        },
    )()
    profile = profile_for_runtime(settings)
    assert profile.tokenizer_name == "/models/tokenizer"


def test_missing_on_disk_tokenizer_fails_loudly(tmp_path: Path) -> None:
    from rag_solution.search.tokenizer_loader import clear_tokenizer_cache, load_generation_tokenizer

    clear_tokenizer_cache()
    missing = str(tmp_path / "missing-tokenizer")
    profile = ModelProfile(
        model_id="Qwen/Qwen3-1.7B",
        tokenizer_name=missing,
        context_tokens=16_384,
        answer_tokens=1024,
        history_tokens=2048,
        supports_thinking=False,
        thinking_budget_tokens=0,
    )
    with pytest.raises(ConfigurationError, match="does not exist"):
        load_generation_tokenizer(profile)
