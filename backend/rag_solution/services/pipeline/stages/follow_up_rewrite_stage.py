"""Rewrite follow-up questions for retrieval only (not generation)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from core.logging_utils import get_logger
from rag_solution.services.pipeline.base_stage import BaseStage, StageResult
from rag_solution.services.pipeline.search_context import SearchContext

if TYPE_CHECKING:
    from rag_solution.services.pipeline_service import PipelineService

logger = get_logger("services.pipeline.stages.follow_up_rewrite")


class FollowUpRewriteStage(BaseStage):  # pylint: disable=too-few-public-methods
    """One model rewrite when prior complete Q/A exists; skip on first turn."""

    def __init__(self, pipeline_service: PipelineService) -> None:
        super().__init__("FollowUpRewrite")
        self.pipeline_service = pipeline_service

    async def execute(self, context: SearchContext) -> StageResult:
        history: list = []
        if context.search_input.config_metadata:
            history = context.search_input.config_metadata.get("history_pairs") or []
        if not history:
            context.rewritten_query = context.search_input.question
            return StageResult(success=True, context=context)

        try:
            rewritten = self.pipeline_service.query_rewriter.rewrite(context.search_input.question)
            context.rewritten_query = rewritten or context.search_input.question
            logger.info("Follow-up rewrite: %r -> %r", context.search_input.question, context.rewritten_query)
            return StageResult(success=True, context=context)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            return await self._handle_error(context, exc)
