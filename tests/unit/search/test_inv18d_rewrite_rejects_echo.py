"""INV-18d: rewrite must not echo the Follow-up; one stricter retry (owning slice 3b)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

from rag_solution.schemas.search_schema import SearchInput
from rag_solution.services.pipeline.search_context import SearchContext
from rag_solution.services.pipeline.stages.follow_up_rewrite_stage import FollowUpRewriteStage

pytestmark = pytest.mark.unit

_IBM_2025_USER = "What was IBM's total revenue for 2025 in millions of dollars?"
_FOLLOW_UP = "And the year before?"
_GOOD = "What was IBM's total revenue for 2024 in millions of dollars?"


def test_inv18d_rewrite_prompt_includes_worked_example_without_assistant_figures() -> None:
    prompt = FollowUpRewriteStage._rewrite_prompt(
        _FOLLOW_UP,
        [{"user": _IBM_2025_USER, "assistant": "Total revenue, 2025 = $ 67,535"}],
        retry=False,
    )
    assert "Do not copy the Follow-up" in prompt
    assert "Rewritten search query: What was IBM's total revenue for 2024" in prompt
    assert "Assistant:" not in prompt
    assert "67,535" not in prompt


def test_inv18d_echo_triggers_one_retry_then_accepts_expansion() -> None:
    calls: list[str] = []

    class EchoThenGoodProvider:
        def generate_text(self, *, user_id, prompt, model_parameters):
            del user_id, model_parameters
            calls.append(prompt)
            if len(calls) == 1:
                return _FOLLOW_UP
            return _GOOD

    class FakePipeSvc:
        query_rewriter = None
        db = None

        def _validate_configuration(self, pid, uid):
            del pid, uid
            return (SimpleNamespace(), SimpleNamespace(), EchoThenGoodProvider())

    stage = FollowUpRewriteStage(FakePipeSvc())
    uid, cid = uuid4(), uuid4()
    ctx = SearchContext(
        search_input=SearchInput(
            question=_FOLLOW_UP,
            collection_id=cid,
            user_id=uid,
            config_metadata={"history_pairs": [{"user": _IBM_2025_USER, "assistant": "ignored"}]},
        ),
        user_id=uid,
        collection_id=cid,
    )
    ctx.pipeline_id = uuid4()
    res = asyncio.run(stage.execute(ctx))
    assert res.success is True
    assert len(calls) == 2
    assert "Your previous output copied the Follow-up" in calls[1]
    assert ctx.rewritten_query == _GOOD


def test_inv18d_is_echo_normalization() -> None:
    assert FollowUpRewriteStage._is_echo("And the year before?", "And the year before?")
    assert FollowUpRewriteStage._is_echo("And the year before?", "and the year before")
    assert not FollowUpRewriteStage._is_echo(_FOLLOW_UP, _GOOD)
