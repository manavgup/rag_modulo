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
            rewrite_input = self._question_with_transcript(context.search_input.question, history)
            rewritten = self.pipeline_service.query_rewriter.rewrite(rewrite_input) or context.search_input.question
            context.rewritten_query = self._retrieval_question(rewritten, context.search_input.question)
            logger.info("Follow-up rewrite: %r -> %r", context.search_input.question, context.rewritten_query)
            return StageResult(success=True, context=context)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            return await self._handle_error(context, exc)

    @staticmethod
    def _question_with_transcript(question: str, history: list) -> str:
        """Prefix prior complete Q/A so the rewrite model sees conversation context."""
        lines: list[str] = []
        for item in reversed(history):
            if isinstance(item, dict):
                user_text = item.get("user", "")
                assistant_text = item.get("assistant", "")
            else:
                user_text = getattr(item, "user", "")
                assistant_text = getattr(item, "assistant", "")
            lines.append(f"User: {user_text}\nAssistant: {assistant_text}")
        lines.append(f"User: {question}")
        return "\n".join(lines)

    @staticmethod
    def _retrieval_question(rewritten: str, fallback: str) -> str:
        """Use model-distilled query; if rewriter echoed the transcript, keep the latest user turn."""
        text = rewritten.strip()
        if text.count("User:") > 1 or (text.count("\n") and "User:" in text):
            return text.rsplit("User:", 1)[-1].strip() or fallback
        return text or fallback
