"""Regression tests for invariant counterexamples (INV-01,07,08,10,11,13,19,18b).

Imports are lazy so intermediate stack slices only collect tests whose modules exist.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

pytestmark = pytest.mark.unit


def test_inv01_validate_budget_rejects_negative_and_zero_context() -> None:
    from core.custom_exceptions import ConfigurationError
    from rag_solution.search.model_profile import ModelProfile

    bad = ModelProfile(
        model_id="bad",
        tokenizer_name="wordlevel_whitespace",
        context_tokens=0,
        answer_tokens=-500,
        history_tokens=-100,
        supports_thinking=False,
        thinking_budget_tokens=-10,
    )
    with pytest.raises(ConfigurationError):
        bad.validate_budget()


def test_inv07_empty_and_none_chunks_align_sources_with_prompt() -> None:
    pytest.importorskip("rag_solution.search.prompt_assembly")
    from rag_solution.search.model_profile import GenerationMode, local_fixture_profile
    from rag_solution.search.prompt_assembly import PromptTemplateView, assemble_generation_prompt
    from rag_solution.search.tokenizer_loader import load_generation_tokenizer
    from vectordbs.data_types import DocumentChunk, QueryResult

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


def test_inv08_history_selection_respects_wrapper_tokens() -> None:
    pytest.importorskip("rag_solution.search.conversation_history")
    pytest.importorskip("rag_solution.search.prompt_assembly")
    from rag_solution.search.conversation_history import QAPair, select_qa_pairs_for_history
    from rag_solution.search.model_profile import ModelProfile, count_text_tokens
    from rag_solution.search.prompt_assembly import _format_history
    from rag_solution.search.tokenizer_loader import load_generation_tokenizer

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


def test_inv10_11_inline_citations_stable_and_drop_unknown() -> None:
    pytest.importorskip("rag_solution.search.inline_citations")
    pytest.importorskip("rag_solution.search.response_schema")
    from rag_solution.search.inline_citations import validate_inline_citations
    from rag_solution.search.response_schema import SourceItem

    s1 = SourceItem(
        source_id="S1",
        document_name="ibm.pdf",
        excerpt="rev",
        chunk_id="c1",
        document_id=uuid4(),
        score=0.9,
    )
    cleaned_a, updated_a = validate_inline_citations("See [S[S99]99].", [s1])
    assert "[S99]" not in cleaned_a
    assert updated_a[0].cited is False

    cleaned_b1, updated_b1 = validate_inline_citations("See [S[S99]1].", [s1])
    cleaned_b2, updated_b2 = validate_inline_citations(cleaned_b1, updated_b1)
    assert cleaned_b1 == cleaned_b2
    assert updated_b1[0].cited == updated_b2[0].cited
    assert "[S1]" in cleaned_b1
    assert updated_b1[0].cited is True


def test_inv13_thinking_channels_orphan_nested_and_trailing() -> None:
    pytest.importorskip("rag_solution.search.thinking_channels")
    from rag_solution.search.thinking_channels import strip_thinking_channels, thinking_channel_incomplete

    t_a = "<think>ok</think> answer <think>unclosed secret"
    assert thinking_channel_incomplete(t_a) is True

    t_b = "<think>outer <think>inner</think> secret</think> answer"
    assert thinking_channel_incomplete(t_b) is False
    assert strip_thinking_channels(t_b) == "answer"
    assert "secret" not in strip_thinking_channels(t_b)

    t_c = "secret reasoning</think> final answer"
    assert thinking_channel_incomplete(t_c) is False
    assert strip_thinking_channels(t_c) == "final answer"


def test_inv19_no_typeerror_fallback_and_uses_cfg_profile() -> None:
    pytest.importorskip("rag_solution.services.pipeline.stages.generation_stage")
    from rag_solution.schemas.search_schema import SearchInput
    from rag_solution.search.model_profile import GenerationMode, ModelProfile
    from rag_solution.services.pipeline.search_context import SearchContext
    from rag_solution.services.pipeline.stages.generation_stage import GenerationStage
    from vectordbs.data_types import DocumentChunk, QueryResult

    if not hasattr(GenerationStage, "_call_provider"):
        pytest.skip("GenerationStage._call_provider not on this slice")

    class LegacyProvider:
        def generate_text(self, *, user_id, prompt, model_parameters):
            return "should not be reached"

    stage = GenerationStage(SimpleNamespace())
    with pytest.raises(TypeError):
        stage._call_provider(
            provider=LegacyProvider(),
            user_id=uuid4(),
            prompt="test",
            model_parameters=SimpleNamespace(),
            request_options={"extra_body": {"chat_template_kwargs": {"enable_thinking": True}}},
        )

    captured_opts: list = []

    class CaptureProvider:
        def generate_text(self, *, user_id, prompt, model_parameters, request_options=None):
            captured_opts.append(request_options)
            return "answer [S1]"

    class FakePipeSvc:
        settings = SimpleNamespace(search_model_profile="local_fixture", max_context_length=512)

        def _validate_configuration(self, pid, uid):
            return (SimpleNamespace(), SimpleNamespace(), CaptureProvider())

        def _get_templates(self, uid):
            return (
                SimpleNamespace(
                    template_format="EVIDENCE:\n{context}\nQUESTION:\n{question}",
                    context_strategy=None,
                ),
                None,
            )

    thinking_profile = ModelProfile(
        model_id="think",
        tokenizer_name="wordlevel_whitespace",
        context_tokens=512,
        answer_tokens=64,
        history_tokens=64,
        supports_thinking=True,
        thinking_budget_tokens=32,
    )
    stage2 = GenerationStage(FakePipeSvc())
    uid, cid = uuid4(), uuid4()
    ctx = SearchContext(
        search_input=SearchInput(question="Q?", collection_id=cid, user_id=uid, generation_mode=GenerationMode.deep),
        user_id=uid,
        collection_id=cid,
        model_profile=thinking_profile,
    )
    ctx.pipeline_id = uuid4()
    ctx.query_results = [
        QueryResult(
            chunk=DocumentChunk(chunk_id="c1", text="Evidence text.", document_id=str(uuid4())),
            score=0.9,
        )
    ]
    ctx.document_metadata = []
    res = asyncio.run(stage2.execute(ctx))
    assert res.success is True
    assert captured_opts and captured_opts[0] is not None


def test_inv18b_rewrite_strips_thinking_from_query() -> None:
    pytest.importorskip("rag_solution.services.pipeline.stages.follow_up_rewrite_stage")
    from rag_solution.schemas.search_schema import SearchInput
    from rag_solution.services.pipeline.search_context import SearchContext
    from rag_solution.services.pipeline.stages.follow_up_rewrite_stage import FollowUpRewriteStage

    # Pass-through stub on early slices does not rewrite or strip thinking.
    if not hasattr(FollowUpRewriteStage, "execute"):
        pytest.skip("FollowUpRewriteStage.execute not on this slice")

    class ThinkProvider:
        def generate_text(self, *, user_id, prompt, model_parameters):
            return "<think>User refers to IBM 2024.</think> IBM 2024 total revenue"

    class FakePipeSvc:
        query_rewriter = None
        db = None

        def _validate_configuration(self, pid, uid):
            return (SimpleNamespace(), SimpleNamespace(), ThinkProvider())

    stage = FollowUpRewriteStage(FakePipeSvc())
    uid, cid = uuid4(), uuid4()
    ctx = SearchContext(
        search_input=SearchInput(
            question="and the year before?",
            collection_id=cid,
            user_id=uid,
            config_metadata={"history_pairs": [{"user": "IBM 2025 revenue?", "assistant": "$67,535M"}]},
        ),
        user_id=uid,
        collection_id=cid,
    )
    ctx.pipeline_id = uuid4()
    res = asyncio.run(stage.execute(ctx))
    assert res.success is True
    assert "<think>" not in (ctx.rewritten_query or "")
    assert "IBM 2024" in (ctx.rewritten_query or "")
