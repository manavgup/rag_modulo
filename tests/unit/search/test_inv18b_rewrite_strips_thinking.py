"""INV-18b: follow-up rewrite strips thinking channels from the rewritten query."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

from rag_solution.schemas.search_schema import SearchInput
from rag_solution.services.pipeline.search_context import SearchContext
from rag_solution.services.pipeline.stages.follow_up_rewrite_stage import FollowUpRewriteStage

pytestmark = pytest.mark.unit


def test_inv18b_rewrite_strips_thinking_from_query() -> None:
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
