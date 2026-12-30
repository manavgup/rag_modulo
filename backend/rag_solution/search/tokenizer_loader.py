"""Load generation tokenizers for prompt budgeting."""

from __future__ import annotations

from functools import lru_cache

from tokenizers import Tokenizer, models, pre_tokenizers
from transformers import AutoTokenizer, PreTrainedTokenizerBase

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
    from pathlib import Path

    if tokenizer_name.startswith("/") and not Path(tokenizer_name).exists():
        return WhitespaceWordTokenizer()
    try:
        return AutoTokenizer.from_pretrained(tokenizer_name, trust_remote_code=True)
    except (OSError, ValueError, RuntimeError):
        return WhitespaceWordTokenizer()


def load_generation_tokenizer(profile: ModelProfile) -> PreTrainedTokenizerBase | WhitespaceWordTokenizer:
    return _load_tokenizer_by_name(profile.tokenizer_name)
