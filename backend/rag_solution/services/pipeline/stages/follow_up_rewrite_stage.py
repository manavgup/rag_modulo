"""Rewrite follow-up questions for retrieval only (not generation)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from core.logging_utils import get_logger
from rag_solution.services.pipeline.base_stage import BaseStage, StageResult
from rag_solution.services.pipeline.search_context import SearchContext

if TYPE_CHECKING:
    from rag_solution.services.pipeline_service import PipelineService

logger = get_logger("services.pipeline.stages.follow_up_rewrite")

_REWRITE_SYSTEM = (
    "Rewrite the latest user follow-up into one self-contained search query. "
    "Use the conversation history for entities and years. "
    "Return only the rewritten query text, with no preamble."
)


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
            rewritten = self._rewrite_with_model(context.search_input.question, history, context)
            context.rewritten_query = rewritten.strip() or context.search_input.question
            logger.info("Follow-up rewrite: %r -> %r", context.search_input.question, context.rewritten_query)
            return StageResult(success=True, context=context)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            return await self._handle_error(context, exc)

    def _rewrite_with_model(self, question: str, history: list, context: SearchContext) -> str:
        """One LLM rewrite call with history + follow-up. No text heuristics."""
        # Prefer an injectable rewriter (acceptance harness / tests).
        rewriter = getattr(self.pipeline_service, "query_rewriter", None)
        rewrite_fn = getattr(rewriter, "rewrite", None) if rewriter is not None else None
        prompt = self._rewrite_prompt(question, history)

        # Production path: if rewriter is the no-op SimpleQueryRewriter, call the generation provider.
        if rewrite_fn is not None and not self._is_noop_rewriter(rewriter):
            return str(rewrite_fn(prompt) or question)

        if not context.pipeline_id:
            # Resolution stage may not have run yet in odd test wiring; still prefer provider.
            pass

        _, llm_parameters, provider = self.pipeline_service._validate_configuration(  # pylint: disable=protected-access
            context.pipeline_id,
            context.user_id,
        )
        raw = provider.generate_text(
            user_id=context.user_id,
            prompt=prompt,
            model_parameters=llm_parameters,
        )
        text = raw[0] if isinstance(raw, list) else str(raw)
        return text.strip() or question

    @staticmethod
    def _is_noop_rewriter(rewriter: object) -> bool:
        """True when QueryRewriter only contains SimpleQueryRewriter (returns input unchanged)."""
        rewriters = getattr(rewriter, "rewriters", None)
        if not rewriters:
            # Bare Mock / callable-style rewriter from tests is not a no-op.
            return False
        from rag_solution.query_rewriting.query_rewriter import SimpleQueryRewriter

        return all(isinstance(item, SimpleQueryRewriter) for item in rewriters)

    @staticmethod
    def _rewrite_prompt(question: str, history: list) -> str:
        lines: list[str] = [_REWRITE_SYSTEM, "", "Conversation:"]
        for item in reversed(history):
            if isinstance(item, dict):
                user_text = item.get("user", "")
                assistant_text = item.get("assistant", "")
            else:
                user_text = getattr(item, "user", "")
                assistant_text = getattr(item, "assistant", "")
            lines.append(f"User: {user_text}")
            lines.append(f"Assistant: {assistant_text}")
        lines.append("")
        lines.append(f"Follow-up: {question}")
        lines.append("Rewritten search query:")
        return "\n".join(lines)
