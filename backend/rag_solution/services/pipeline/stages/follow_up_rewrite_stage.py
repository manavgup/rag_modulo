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
    "Rewrite the latest user follow-up into one self-contained search question. "
    "Use prior user messages for entities and years. "
    "Return only the question text — no preamble, no answers, and no dollar amounts or figures."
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
            text = str(rewrite_fn(prompt) or question)
            return self._clean_rewrite(text) or question

        if not context.pipeline_id:
            # Resolution stage may not have run yet in odd test wiring; still prefer provider.
            pass

        _, llm_parameters, provider = self.pipeline_service._validate_configuration(  # pylint: disable=protected-access
            context.pipeline_id,
            context.user_id,
        )
        # INV-16: close DB txn opened by config load before the model call.
        self._end_db_transaction()
        raw = provider.generate_text(
            user_id=context.user_id,
            prompt=prompt,
            model_parameters=llm_parameters,
        )
        # SM-03: unwrap ProviderCompletion so reasoning_content never enters retrieval.
        text = self._completion_text(raw)
        return self._clean_rewrite(text.strip() or question) or question

    @staticmethod
    def _completion_text(raw: object) -> str:
        from rag_solution.generation.reasoning_adapter import ProviderCompletion

        if isinstance(raw, ProviderCompletion):
            return (raw.content or "").strip()
        if isinstance(raw, list):
            return str(raw[0]).strip() if raw else ""
        return str(raw).strip()

    def _end_db_transaction(self) -> None:
        db = getattr(self.pipeline_service, "db", None)
        if db is None:
            return
        if getattr(db, "in_transaction", lambda: False)():
            db.rollback()

    @staticmethod
    def _clean_rewrite(text: str) -> str:
        from rag_solution.search.thinking_channels import strip_thinking_channels, thinking_channel_incomplete

        if thinking_channel_incomplete(text):
            # Drop incomplete thinking; keep anything after a closed block if present.
            text = strip_thinking_channels(text + "</think>")
        else:
            text = strip_thinking_channels(text)
        return text.strip()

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
        # User turns only: assistant answers quote chunk figures that small models
        # copy into retrieval queries (e.g. "Total revenue, 2024 = $ 67,535").
        lines: list[str] = [_REWRITE_SYSTEM, "", "Conversation:"]
        for item in reversed(history):
            if isinstance(item, dict):
                user_text = item.get("user", "")
            else:
                user_text = getattr(item, "user", "")
            if user_text:
                lines.append(f"User: {user_text}")
        lines.append("")
        lines.append(f"Follow-up: {question}")
        lines.append("Rewritten search query:")
        return "\n".join(lines)
