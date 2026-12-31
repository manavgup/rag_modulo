"""INV-18c: rewrite prompt uses prior user turns only — no assistant figures (owning slice 3b)."""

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
_IBM_2025_ASSISTANT = (
    "The total revenue for IBM in 2025 was **$67,535 million**. "
    "This is explicitly stated in the context provided:\n\n"
    "> Total revenue, 2025 = $ 67,535.\n\n"
    "Answer: [S1] Total revenue, 2025 = $ 67,535."
)
_FOLLOW_UP = "And the year before?"


def test_inv18c_rewrite_prompt_omits_assistant_answer_figures() -> None:
    """Cloud E2E failure mode: assistant quotes `Total revenue, 2025 = $ 67,535` and the
    small model copies that shape into the retrieval query as
    `Total revenue, 2024 = $ 67,535`. Prompt must not carry those figures.
    """
    prompt = FollowUpRewriteStage._rewrite_prompt(
        _FOLLOW_UP,
        [{"user": _IBM_2025_USER, "assistant": _IBM_2025_ASSISTANT}],
    )
    assert "Assistant:" not in prompt
    assert "67,535" not in prompt
    assert "Total revenue, 2025 =" not in prompt
    assert "IBM" in prompt
    assert "2025" in prompt
    assert _FOLLOW_UP in prompt
    assert "self-contained search question" in prompt.lower() or "question" in prompt.lower()


def test_inv18c_followup_rewrite_uses_user_history_without_answer_leak() -> None:
    captured: dict[str, str] = {}

    class CapturingProvider:
        def generate_text(self, *, user_id, prompt, model_parameters):
            captured["prompt"] = prompt
            return "What was IBM's total revenue for 2024 in millions of dollars?"

    class FakePipeSvc:
        query_rewriter = None
        db = None

        def _validate_configuration(self, pid, uid):
            return (SimpleNamespace(), SimpleNamespace(), CapturingProvider())

    stage = FollowUpRewriteStage(FakePipeSvc())
    uid, cid = uuid4(), uuid4()
    ctx = SearchContext(
        search_input=SearchInput(
            question=_FOLLOW_UP,
            collection_id=cid,
            user_id=uid,
            config_metadata={"history_pairs": [{"user": _IBM_2025_USER, "assistant": _IBM_2025_ASSISTANT}]},
        ),
        user_id=uid,
        collection_id=cid,
    )
    ctx.pipeline_id = uuid4()
    res = asyncio.run(stage.execute(ctx))
    assert res.success is True
    assert "67,535" not in captured["prompt"]
    assert "Assistant:" not in captured["prompt"]
    assert ctx.rewritten_query == "What was IBM's total revenue for 2024 in millions of dollars?"
    assert "67,535" not in (ctx.rewritten_query or "")
