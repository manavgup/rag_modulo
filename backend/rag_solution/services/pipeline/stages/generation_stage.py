"""
Generation stage.

Assembles the prompt once, calls the LLM once, and normalizes the answer.
Loads provider/templates from the DB, then ends the transaction before the LLM call.
"""

import re
from typing import Any

from core.logging_utils import get_logger
from rag_solution.generation.reasoning_adapter import ProviderCompletion, ReasoningAdapter
from rag_solution.services.pipeline.base_stage import BaseStage, StageResult
from rag_solution.services.pipeline.search_context import SearchContext

logger = get_logger("services.pipeline.stages.generation")


class GenerationStage(BaseStage):  # pylint: disable=too-few-public-methods
    """Generate the final answer from prompt-selected evidence."""

    def __init__(self, pipeline_service: "PipelineService") -> None:  # type: ignore
        super().__init__("Generation")
        self.pipeline_service = pipeline_service
        self.reasoning_adapter = ReasoningAdapter()

    async def execute(self, context: SearchContext) -> StageResult:
        self._log_stage_start(context)

        try:
            if context.query_results is None:
                raise ValueError("Query results not set in context")

            if not context.query_results:
                from rag_solution.search.no_evidence import NO_EVIDENCE_ANSWER

                context.generated_answer = NO_EVIDENCE_ANSWER
                context.document_metadata = []
                context.add_metadata("generation", {"source": "no_evidence", "answer_length": len(NO_EVIDENCE_ANSWER)})
                # SM-01: zero-hit path must still release any read txn opened by prior stages.
                self._end_db_transaction()
                result = StageResult(success=True, context=context)
                self._log_stage_complete(result)
                return result

            if not context.pipeline_id:
                raise ValueError("Pipeline ID not set in context")

            generated_answer = await self._generate_answer_from_documents(context)
            cleaned_answer = self._clean_answer(generated_answer, context)

            logger.info("Answer generated: %d chars", len(cleaned_answer))
            context.generated_answer = cleaned_answer
            context.add_metadata("generation", {"source": "llm", "answer_length": len(cleaned_answer)})

            result = StageResult(success=True, context=context)
            self._log_stage_complete(result)
            return result

        except (ValueError, AttributeError, TypeError, KeyError, RuntimeError) as e:
            return await self._handle_error(context, e)

    async def _generate_answer_from_documents(self, context: SearchContext) -> str:
        if context.llm_provider is not None and context.llm_parameters is not None and context.rag_template is not None:
            llm_parameters = context.llm_parameters
            provider = context.llm_provider
            rag_template = context.rag_template
        else:
            _, llm_parameters, provider = self.pipeline_service._validate_configuration(
                context.pipeline_id,
                context.user_id,  # pylint: disable=protected-access
            )
            rag_template, _ = self.pipeline_service._get_templates(context.user_id)  # pylint: disable=protected-access

        from rag_solution.search.model_profile import GenerationMode, profile_for_runtime
        from rag_solution.search.no_evidence import NO_EVIDENCE_ANSWER
        from rag_solution.search.prompt_assembly import AssembledPrompt, PromptTemplateView, assemble_generation_prompt
        from rag_solution.search.tokenizer_loader import load_generation_tokenizer

        settings = self.pipeline_service.settings
        # Prefer cfg.profile from SearchPipeline.run; fall back for unit tests that omit it.
        profile = context.model_profile or profile_for_runtime(settings)
        tokenizer = load_generation_tokenizer(profile)
        fmt = getattr(rag_template, "template_format", None) or getattr(settings, "rag_prompt_template", None)
        template_view = PromptTemplateView(template_format=str(fmt or "EVIDENCE:\n{context}\nQUESTION:\n{question}"))
        mode = getattr(context.search_input, "generation_mode", None) or GenerationMode.fast
        from rag_solution.search.conversation_history import QAPair

        history_pairs: list[QAPair] = []
        if context.search_input.config_metadata:
            for item in context.search_input.config_metadata.get("history_pairs", []):
                history_pairs.append(QAPair.model_validate(item))

        candidates = list(context.query_results)
        strategy = getattr(rag_template, "context_strategy", None)
        if isinstance(strategy, dict) and strategy.get("max_chunks"):
            candidates = candidates[: int(strategy["max_chunks"])]
        assembled: AssembledPrompt = assemble_generation_prompt(
            profile=profile,
            tokenizer=tokenizer,
            template=template_view,
            original_question=context.search_input.question,
            history_pairs=history_pairs,
            candidate_chunks=candidates,
            generation_mode=mode,
            document_metadata=context.document_metadata or [],
        )
        context.query_results = assembled.selected_chunks
        context.add_metadata(
            "prompt_selected_chunk_ids", [c.chunk.chunk_id for c in assembled.selected_chunks if c.chunk]
        )
        context.add_metadata("assembled_sources", [s.model_dump(mode="json") for s in assembled.sources])

        if assembled.no_evidence:
            context.query_results = []
            context.document_metadata = []
            # Still end any DB txn opened by config/template loads.
            self._end_db_transaction()
            return NO_EVIDENCE_ANSWER

        self._log_llm_context(
            context.search_input.question, assembled.prompt_text, assembled.selected_chunks, context.user_id
        )

        request_options = self.reasoning_adapter.build_request_options(profile, mode)
        # INV-16/17: close the read transaction before the model call so save_turn can begin().
        self._end_db_transaction()
        raw = self._call_provider(
            provider=provider,
            user_id=context.user_id,
            prompt=assembled.prompt_text,
            model_parameters=llm_parameters,
            request_options=request_options,
        )
        completion = self._to_completion(raw)
        return self.reasoning_adapter.extract_answer(completion, profile, mode)

    def _end_db_transaction(self) -> None:
        db = getattr(self.pipeline_service, "db", None)
        if db is None:
            return
        if getattr(db, "in_transaction", lambda: False)():
            db.rollback()

    def _call_provider(
        self,
        *,
        provider: Any,
        user_id: Any,
        prompt: str,
        model_parameters: Any,
        request_options: dict[str, object],
    ) -> Any:
        """Call generate_text with request_options (no silent TypeError fallback)."""
        return provider.generate_text(
            user_id=user_id,
            prompt=prompt,
            model_parameters=model_parameters,
            request_options=request_options or None,
        )

    @staticmethod
    def _to_completion(raw: Any) -> ProviderCompletion:
        if isinstance(raw, ProviderCompletion):
            return raw
        if isinstance(raw, list):
            return ProviderCompletion(content=str(raw[0]) if raw else "")
        if isinstance(raw, dict):
            return ProviderCompletion(
                content=str(raw.get("content") or raw.get("answer") or ""),
                reasoning_content=raw.get("reasoning_content"),
                raw=raw,
            )
        return ProviderCompletion(content=str(raw))

    def _clean_answer(self, answer: str, context: SearchContext) -> str:
        cleaned = answer.strip()
        cleaned = re.sub(r"^(Answer|Response|Result):\s*", "", cleaned, flags=re.IGNORECASE)
        from rag_solution.search.model_profile import GenerationMode
        from rag_solution.search.thinking_channels import strip_thinking_channels, thinking_channel_incomplete

        mode = getattr(context.search_input, "generation_mode", None) or GenerationMode.fast
        if thinking_channel_incomplete(cleaned):
            raise ValueError("Model output contains incomplete thinking channel")
        cleaned = strip_thinking_channels(cleaned)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        cleaned = cleaned.strip()
        del mode
        return cleaned

    def _log_llm_context(self, query: str, context_text: str, query_results, user_id) -> None:
        if not getattr(self.pipeline_service.settings, "rag_debug_write_files", False):
            return
        try:
            import os
            import tempfile
            from datetime import datetime

            debug_dir = os.path.join(tempfile.gettempdir(), "rag_debug")
            os.makedirs(debug_dir, exist_ok=True)
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            debug_file = f"{debug_dir}/context_to_llm_{timestamp}.txt"
            with open(debug_file, "w", encoding="utf-8") as f:
                f.write(f"Query: {query}\nUser: {user_id}\nChunks: {len(query_results)}\n\n{context_text}\n")
            logger.info("LLM context logged to: %s", debug_file)
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning("Failed to log LLM context: %s", e)
