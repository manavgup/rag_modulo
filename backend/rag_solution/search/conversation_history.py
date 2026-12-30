"""Tokenizer-bounded conversation history for generation prompts."""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from rag_solution.search.model_profile import ModelProfile, count_text_tokens


class QAPair(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user: str
    assistant: str


def select_qa_pairs_for_history(
    pairs: list[QAPair],
    profile: ModelProfile,
    tokenizer: object,
) -> list[QAPair]:
    """Include newest complete Q/A pairs until history_tokens exhausted."""
    if not pairs:
        return []
    budget = profile.history_tokens
    selected: list[QAPair] = []
    for pair in pairs:
        text = f"User: {pair.user}\nAssistant: {pair.assistant}\n"
        cost = count_text_tokens(tokenizer, text)
        if cost <= budget:
            selected.insert(0, pair)
            budget -= cost
            continue
        if not selected:
            truncated = _truncate_pair(pair, profile, tokenizer, budget)
            if truncated is not None:
                return [truncated]
        break
    return selected


def _truncate_pair(pair: QAPair, profile: ModelProfile, tokenizer: object, budget: int) -> QAPair | None:
    if budget <= 0:
        return None
    user_tokens = count_text_tokens(tokenizer, pair.user)
    assistant_tokens = count_text_tokens(tokenizer, pair.assistant)
    if user_tokens + assistant_tokens <= budget:
        return pair
    if user_tokens >= budget:
        return QAPair(user=_truncate_to_tokens(pair.user, tokenizer, budget), assistant="")
    remaining = budget - user_tokens
    return QAPair(user=pair.user, assistant=_truncate_to_tokens(pair.assistant, tokenizer, remaining))


def _truncate_to_tokens(text: str, tokenizer: object, max_tokens: int) -> str:
    words = text.split()
    low, high = 0, len(words)
    while low < high:
        mid = (low + high + 1) // 2
        candidate = " ".join(words[:mid])
        if count_text_tokens(tokenizer, candidate) <= max_tokens:
            low = mid
        else:
            high = mid - 1
    return " ".join(words[:low])