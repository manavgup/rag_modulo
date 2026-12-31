"""Unit tests for assemble_generation_prompt (slice 2b)."""

import pytest

from rag_solution.search.model_profile import GenerationMode, profile_for_runtime
from rag_solution.search.prompt_assembly import PromptTemplateView, assemble_generation_prompt
from rag_solution.search.tokenizer_loader import WhitespaceWordTokenizer
from tests.unit.spec.behavioral_search import FISCAL_2024, QUESTION_2024, result_for

pytestmark = pytest.mark.unit


def test_no_chunks_yields_no_evidence() -> None:
    settings = type("S", (), {"max_context_length": 16_384})()
    profile = profile_for_runtime(settings)
    assembled = assemble_generation_prompt(
        profile=profile,
        tokenizer=WhitespaceWordTokenizer(),
        template=PromptTemplateView(),
        original_question=QUESTION_2024,
        history_pairs=[],
        candidate_chunks=[],
        generation_mode=GenerationMode.fast,
    )
    assert assembled.no_evidence
    assert assembled.selected_chunks == []


def test_whole_chunks_only_drops_oversized() -> None:
    settings = type("S", (), {"max_context_length": 16_384})()
    profile = profile_for_runtime(settings)
    corpus = result_for(FISCAL_2024, "atlas-24")
    oversized = result_for("oversized " * 17_000, "oversized")
    assembled = assemble_generation_prompt(
        profile=profile,
        tokenizer=WhitespaceWordTokenizer(),
        template=PromptTemplateView(template_format="EVIDENCE:\n{context}\nQUESTION:\n{question}"),
        original_question=QUESTION_2024,
        history_pairs=[],
        candidate_chunks=[corpus, oversized],
        generation_mode=GenerationMode.fast,
    )
    assert not assembled.no_evidence
    assert len(assembled.selected_chunks) == 1
    assert "oversized" not in assembled.prompt_text
