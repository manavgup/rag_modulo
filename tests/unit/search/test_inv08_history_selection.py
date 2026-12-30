"""INV-08: history selection respects wrapper tokens in the formatted history."""

from __future__ import annotations

import pytest

from rag_solution.search.conversation_history import QAPair, select_qa_pairs_for_history
from rag_solution.search.model_profile import ModelProfile, count_text_tokens
from rag_solution.search.prompt_assembly import _format_history
from rag_solution.search.tokenizer_loader import load_generation_tokenizer

pytestmark = pytest.mark.unit


def test_inv08_history_selection_respects_wrapper_tokens() -> None:
    profile = ModelProfile(
        model_id="test",
        tokenizer_name="wordlevel_whitespace",
        context_tokens=100,
        answer_tokens=20,
        history_tokens=4,
    )
    profile.validate_budget()
    tok = load_generation_tokenizer(profile)
    pair = QAPair(user="IBM revenue", assistant="67535 million")
    selected = select_qa_pairs_for_history([pair], profile, tok)
    formatted = _format_history(selected)
    assert count_text_tokens(tok, formatted) <= profile.history_tokens
