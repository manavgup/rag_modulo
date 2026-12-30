"""Tokenizer-bounded conversation history for generation prompts."""

from __future__ import annotations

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
    """Truncate so the *formatted* history line fits within budget (wrappers included)."""
    del profile
    if budget <= 0:
        return None
    if count_text_tokens(tokenizer, f"User: {pair.user}\nAssistant: {pair.assistant}\n") <= budget:
        return pair
    # Binary-search assistant length, then user length, against formatted cost.
    user = pair.user
    assistant = pair.assistant
    # Shrink assistant first
    words_a = assistant.split()
    low, high = 0, len(words_a)
    best_a = ""
    while low <= high:
        mid = (low + high) // 2
        cand_a = " ".join(words_a[:mid])
        formatted = f"User: {user}\nAssistant: {cand_a}\n"
        if count_text_tokens(tokenizer, formatted) <= budget:
            best_a = cand_a
            low = mid + 1
        else:
            high = mid - 1
    assistant = best_a
    if count_text_tokens(tokenizer, f"User: {user}\nAssistant: {assistant}\n") <= budget:
        return QAPair(user=user, assistant=assistant)
    # Shrink user as well
    words_u = user.split()
    low, high = 0, len(words_u)
    best_u = ""
    while low <= high:
        mid = (low + high) // 2
        cand_u = " ".join(words_u[:mid])
        formatted = f"User: {cand_u}\nAssistant: \n"
        if count_text_tokens(tokenizer, formatted) <= budget:
            best_u = cand_u
            low = mid + 1
        else:
            high = mid - 1
    if not best_u and count_text_tokens(tokenizer, "User: \nAssistant: \n") > budget:
        return None
    return QAPair(user=best_u, assistant="")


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
