"""INV-19: generation passes request_options and does not fall back on TypeError."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

from rag_solution.schemas.search_schema import SearchInput
from rag_solution.search.model_profile import GenerationMode, ModelProfile
from rag_solution.services.pipeline.search_context import SearchContext
from rag_solution.services.pipeline.stages.generation_stage import GenerationStage
from vectordbs.data_types import DocumentChunk, QueryResult

pytestmark = pytest.mark.unit


def test_inv19_no_typeerror_fallback_and_uses_cfg_profile() -> None:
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
