"""INV-07: empty/none chunks must not desynchronize source IDs from the prompt."""

from __future__ import annotations

from uuid import uuid4

import pytest

from rag_solution.search.model_profile import GenerationMode, local_fixture_profile
from rag_solution.search.prompt_assembly import PromptTemplateView, assemble_generation_prompt
from rag_solution.search.tokenizer_loader import load_generation_tokenizer
from vectordbs.data_types import DocumentChunk, QueryResult

pytestmark = pytest.mark.unit


def test_inv07_empty_and_none_chunks_align_sources_with_prompt() -> None:
    profile = local_fixture_profile(512)
    tok = load_generation_tokenizer(profile)
    empty = QueryResult(chunk=DocumentChunk(chunk_id="c-empty", text="", document_id=str(uuid4())), score=0.9)
    none_chunk = QueryResult(chunk=None, score=0.95)
    real = QueryResult(
        chunk=DocumentChunk(chunk_id="c-real", text="IBM 2025 revenue was $67,535M.", document_id=str(uuid4())),
        score=0.90,
    )
    assembled = assemble_generation_prompt(
        profile=profile,
        tokenizer=tok,
        template=PromptTemplateView(),
        original_question="What was IBM 2025 revenue?",
        history_pairs=[],
        candidate_chunks=[empty, none_chunk, real],
        generation_mode=GenerationMode.fast,
    )
    assert assembled.no_evidence is False
    assert [s.source_id for s in assembled.sources] == ["S1"]
    assert "[S1] IBM 2025 revenue was $67,535M." in assembled.prompt_text
    assert "[S2]" not in assembled.prompt_text

    empty_only = assemble_generation_prompt(
        profile=profile,
        tokenizer=tok,
        template=PromptTemplateView(),
        original_question="What was IBM 2025 revenue?",
        history_pairs=[],
        candidate_chunks=[empty],
        generation_mode=GenerationMode.fast,
    )
    assert empty_only.no_evidence is True
    assert empty_only.sources == []
