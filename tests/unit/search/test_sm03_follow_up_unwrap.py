"""SM-03: follow-up rewrite unwraps ProviderCompletion (owning slice 3b)."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from rag_solution.generation.reasoning_adapter import ProviderCompletion
from rag_solution.schemas.search_schema import SearchInput
from rag_solution.services.pipeline.search_context import SearchContext
from rag_solution.services.pipeline.stages.follow_up_rewrite_stage import FollowUpRewriteStage

pytestmark = pytest.mark.unit


def test_sm03a_followup_rewrite_unwraps_provider_completion() -> None:
    class _ThinkingProvider:
        def generate_text(self, **kwargs):
            return ProviderCompletion(
                content="IBM 2024 total revenue",
                reasoning_content="User asked year before after 2025.",
                raw={"id": "chatcmpl-1"},
            )

    pipeline_service = MagicMock()
    pipeline_service.db = None
    pipeline_service.query_rewriter = None
    pipeline_service._validate_configuration.return_value = (None, None, _ThinkingProvider())
    stage = FollowUpRewriteStage(pipeline_service)
    ctx = SearchContext(
        search_input=SearchInput(
            question="And the year before?",
            collection_id=uuid4(),
            user_id=uuid4(),
            config_metadata={"history_pairs": [{"user": "IBM 2025 revenue?", "assistant": "$67,535M"}]},
        ),
        user_id=uuid4(),
        collection_id=uuid4(),
    )
    ctx.pipeline_id = uuid4()
    res = asyncio.run(stage.execute(ctx))
    assert res.success is True
    assert res.context.rewritten_query == "IBM 2024 total revenue"
    assert "ProviderCompletion" not in res.context.rewritten_query
    assert "reasoning_content" not in res.context.rewritten_query
