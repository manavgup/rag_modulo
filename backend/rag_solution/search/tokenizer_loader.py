"""Load generation tokenizers for prompt budgeting."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from tokenizers import Tokenizer, models, pre_tokenizers
from transformers import AutoTokenizer, PreTrainedTokenizerBase

from core.custom_exceptions import ConfigurationError
from rag_solution.search.model_profile import ModelProfile


class WhitespaceWordTokenizer:
    """Offline tokenizer: one token per whitespace-separated word (spec acceptance tests)."""

    def __init__(self) -> None:
        self._inner = Tokenizer(models.WordLevel({"<unk>": 0}, unk_token="<unk>"))
        self._inner.pre_tokenizer = pre_tokenizers.WhitespaceSplit()

    def encode(self, text: str) -> object:
        return self._inner.encode(text)


@lru_cache(maxsize=8)
def _load_tokenizer_by_name(tokenizer_name: str) -> PreTrainedTokenizerBase | WhitespaceWordTokenizer:
    if tokenizer_name == "wordlevel_whitespace":
        return WhitespaceWordTokenizer()
    if tokenizer_name.startswith("/") and not Path(tokenizer_name).exists():
        raise ConfigurationError(f"Generation tokenizer path does not exist: {tokenizer_name}")
    try:
        return AutoTokenizer.from_pretrained(tokenizer_name, trust_remote_code=True)
    except (OSError, ValueError, RuntimeError) as exc:
        raise ConfigurationError(f"Failed to load generation tokenizer {tokenizer_name!r}: {exc}") from exc


def load_generation_tokenizer(profile: ModelProfile) -> PreTrainedTokenizerBase | WhitespaceWordTokenizer:
    return _load_tokenizer_by_name(profile.tokenizer_name)


def clear_tokenizer_cache() -> None:
    _load_tokenizer_by_name.cache_clear()
