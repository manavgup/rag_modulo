"""Rewrite follow-up questions for retrieval only (not generation)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from core.logging_utils import get_logger
from rag_solution.services.pipeline.base_stage import BaseStage, StageResult
from rag_solution.services.pipeline.search_context import SearchContext

if TYPE_CHECKING:
    from rag_solution.services.pipeline_service import PipelineService

logger = get_logger("services.pipeline.stages.follow_up_rewrite")

_REWRITE_SYSTEM = (
    "Rewrite the Follow-up into one self-contained search question. "
    "Use prior User messages for entities and years. "
    "Output only that question — no preamble, no answers, and no dollar amounts or figures. "
    "Do not copy the Follow-up text unchanged."
)

# Worked example keeps user turns only (INV-18c) and shows the required expansion (INV-18d).
_REWRITE_EXAMPLE = (
    "Example:\n"
    "Conversation:\n"
    "User: What was IBM's total revenue for 2025 in millions of dollars?\n"
    "Follow-up: And the year before?\n"
    "Rewritten search query: What was IBM's total revenue for 2024 in millions of dollars?"
)

_RETRY_SYSTEM = (
    "Your previous output copied the Follow-up unchanged. "
    "Expand it into one self-contained search question using prior User messages "
    "(entities and years). Output only that question — no preamble, no answers, "
    "no dollar amounts, and do not repeat the Follow-up text."
)

_NORMALIZE_RE = re.compile(r"[\W_]+", re.UNICODE)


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
            question = context.search_input.question
            rewritten = self._rewrite_with_model(question, history, context, retry=False)
            if self._is_echo(question, rewritten):
                logger.info("Follow-up rewrite echoed input; retrying once with stricter prompt")
                rewritten = self._rewrite_with_model(question, history, context, retry=True)
            context.rewritten_query = rewritten.strip() or question
            logger.info("Follow-up rewrite: %r -> %r", question, context.rewritten_query)
            return StageResult(success=True, context=context)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            return await self._handle_error(context, exc)

    def _rewrite_with_model(self, question: str, history: list, context: SearchContext, *, retry: bool) -> str:
        """One LLM rewrite call with history + follow-up. No text heuristics for detection."""
        # Prefer an injectable rewriter (acceptance harness / tests).
        rewriter = getattr(self.pipeline_service, "query_rewriter", None)
        rewrite_fn = getattr(rewriter, "rewrite", None) if rewriter is not None else None
        prompt = self._rewrite_prompt(question, history, retry=retry)
        logger.info("Follow-up rewrite prompt (%s):\n%s", "retry" if retry else "initial", prompt)

        # Production path: if rewriter is the no-op SimpleQueryRewriter, call the generation provider.
        if rewrite_fn is not None and not self._is_noop_rewriter(rewriter):
            text = str(rewrite_fn(prompt) or question)
            logger.info("Follow-up rewrite raw model output (%s): %r", "retry" if retry else "initial", text)
            return self._clean_rewrite(text) or question

        if not context.pipeline_id:
            # Resolution stage may not have run yet in odd test wiring; still prefer provider.
            pass

        if context.llm_provider is not None and context.llm_parameters is not None:
            llm_parameters = context.llm_parameters
            provider = context.llm_provider
        else:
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
        logger.info("Follow-up rewrite raw model output (%s): %r", "retry" if retry else "initial", text)
        return self._clean_rewrite(text.strip() or question) or question

    @staticmethod
    def _completion_text(raw: object) -> str:
        from rag_solution.generation.reasoning_adapter import ProviderCompletion

        if isinstance(raw, ProviderCompletion):
            content = (raw.content or "").strip()
            reasoning = (raw.reasoning_content or "").strip()
            if not content and reasoning:
                logger.warning(
                    "Follow-up rewrite: empty content with reasoning_content present (%d chars)",
                    len(reasoning),
                )
            return content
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
    def _normalize_question(text: str) -> str:
        return _NORMALIZE_RE.sub("", (text or "").lower())

    @classmethod
    def _is_echo(cls, question: str, rewritten: str) -> bool:
        q = cls._normalize_question(question)
        r = cls._normalize_question(rewritten)
        return bool(q) and q == r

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
    def _rewrite_prompt(question: str, history: list, *, retry: bool = False) -> str:
        # User turns only: assistant answers quote chunk figures that small models
        # copy into retrieval queries (e.g. "Total revenue, 2024 = $ 67,535").
        system = _RETRY_SYSTEM if retry else _REWRITE_SYSTEM
        lines: list[str] = [system, "", _REWRITE_EXAMPLE, "", "Conversation:"]
        for item in reversed(history):
            user_text = item.get("user", "") if isinstance(item, dict) else getattr(item, "user", "")
            if user_text:
                lines.append(f"User: {user_text}")
        lines.append("")
        lines.append(f"Follow-up: {question}")
        lines.append("Rewritten search query:")
        return "\n".join(lines)
