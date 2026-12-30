"""Rewrite follow-up questions for retrieval only (not generation).

Stage 2f ships a pass-through stub so SearchPipeline imports cleanly.
Stage 3b replaces this with the real one-LLM rewrite path.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from rag_solution.services.pipeline.base_stage import BaseStage, StageResult
from rag_solution.services.pipeline.search_context import SearchContext

if TYPE_CHECKING:
    from rag_solution.services.pipeline_service import PipelineService


class FollowUpRewriteStage(BaseStage):  # pylint: disable=too-few-public-methods
    """Pass-through until Stage 3b wires the model rewrite."""

    def __init__(self, pipeline_service: PipelineService) -> None:
        super().__init__("FollowUpRewrite")
        self.pipeline_service = pipeline_service

    async def execute(self, context: SearchContext) -> StageResult:
        context.rewritten_query = context.search_input.question
        return StageResult(success=True, context=context)
