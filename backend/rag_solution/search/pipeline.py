"""Shared SearchPipeline: resolve → retrieve → rerank → generate."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException
from pydantic import UUID4, BaseModel, ConfigDict, Field

from rag_solution.schemas.search_schema import SearchInput
from rag_solution.search.conversation_history import QAPair
from rag_solution.search.model_profile import GenerationMode, profile_for_runtime
from rag_solution.search.pipeline_config import RagPipelineConfig
from rag_solution.search.response_schema import SearchResponse
from rag_solution.services.pipeline.pipeline_executor import PipelineExecutor
from rag_solution.services.pipeline.search_context import SearchContext
from rag_solution.services.pipeline.stages import (
    FollowUpRewriteStage,
    GenerationStage,
    PipelineResolutionStage,
    RerankingStage,
    RetrievalStage,
)
from vectordbs.data_types import QueryResult

if TYPE_CHECKING:
    from core.config import Settings
    from rag_solution.services.pipeline_service import PipelineService
    from rag_solution.services.search_service import SearchService


class PipelineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str
    collection_id: UUID4
    user_id: UUID4
    session_id: UUID4 | None = None
    history_pairs: list[QAPair] = Field(default_factory=list)
    generation_mode: GenerationMode = GenerationMode.fast
    config_metadata: dict[str, Any] | None = None


@dataclass
class SearchPipeline:
    settings: Settings
    pipeline_service: PipelineService
    search_service: SearchService

    async def run(self, request: PipelineRequest, cfg: RagPipelineConfig) -> SearchResponse:
        if request.generation_mode == GenerationMode.deep and not cfg.profile.supports_thinking:
            raise HTTPException(status_code=422, detail="Deep generation not supported for this model")

        from core.custom_exceptions import ValidationError
        from rag_solution.search.model_profile import question_exceeds_profile_context
        from rag_solution.search.tokenizer_loader import load_generation_tokenizer

        # Stateless search: reject a question that alone cannot fit the window.
        # Chat keeps long turns in the DB; assemble_generation_prompt applies history_tokens.
        if request.session_id is None:
            tokenizer = load_generation_tokenizer(cfg.profile)
            if question_exceeds_profile_context(cfg.profile, tokenizer, request.question, request.generation_mode):
                raise ValidationError("Question exceeds model context window")

        started = time.perf_counter()
        result_context, executor = await self._execute(request, cfg, generate=True)
        output = self.search_service.build_output_from_context(result_context, executor)
        elapsed = time.perf_counter() - started
        return SearchResponse(
            answer=output.answer,
            sources=output.sources or [],
            chunk_provenance=output.chunk_provenance or [],
            rewritten_question=result_context.rewritten_query,
            generation_mode=request.generation_mode,
            execution_time=elapsed,
        )

    async def retrieve(self, request: PipelineRequest, cfg: RagPipelineConfig) -> list[QueryResult]:
        """Resolve, rewrite, and retrieve collection chunks. Does not generate an answer."""
        result_context, _executor = await self._execute(request, cfg, generate=False)
        return list(result_context.query_results or [])

    async def _execute(
        self, request: PipelineRequest, cfg: RagPipelineConfig, generate: bool
    ) -> tuple[SearchContext, PipelineExecutor]:
        metadata = dict(request.config_metadata or {})
        metadata.setdefault("cot_enabled", False)
        metadata["generation_mode"] = request.generation_mode.value
        if not generate:
            metadata.setdefault("top_k", cfg.retrieve.top_k)
        if not (cfg.rerank and cfg.rerank.enabled):
            metadata["disable_rerank"] = True
        if request.history_pairs:
            metadata["history_pairs"] = [pair.model_dump() for pair in request.history_pairs]
        search_input = SearchInput(
            question=request.question,
            collection_id=request.collection_id,
            user_id=request.user_id,
            config_metadata=metadata,
            generation_mode=request.generation_mode,
        )

        context = SearchContext(
            search_input=search_input,
            user_id=request.user_id,
            collection_id=request.collection_id,
            model_profile=cfg.profile,
        )
        context.rewritten_query = request.question
        stages = [
            PipelineResolutionStage(self.pipeline_service),
            FollowUpRewriteStage(self.pipeline_service),
            RetrievalStage(self.pipeline_service),
        ]
        if cfg.rerank and cfg.rerank.enabled:
            stages.append(RerankingStage(self.pipeline_service))
        if generate:
            stages.append(GenerationStage(self.pipeline_service))

        from rag_solution.generation.providers.factory import LLMProviderFactory
        from vectordbs.utils.embeddings import bind_request_embeddings, reset_request_embeddings

        if self.pipeline_service._provider_factory is None:
            self.pipeline_service._provider_factory = LLMProviderFactory(
                self.pipeline_service.db, self.pipeline_service.settings
            )
        from rag_solution.services.user_search_config_store import bind_user_search_config

        tokens = bind_request_embeddings(self.pipeline_service.db, self.pipeline_service._provider_factory)
        executor = PipelineExecutor(stages=stages)
        try:
            result_context = await executor.execute(context)
        finally:
            reset_request_embeddings(tokens)
            bind_user_search_config(None)
        _raise_on_pipeline_failure(result_context)
        return result_context, executor


def build_pipeline_request_from_search_input(
    search_input: SearchInput, settings: Settings
) -> tuple[PipelineRequest, RagPipelineConfig]:
    profile = profile_for_runtime(settings)
    mode = search_input.generation_mode or GenerationMode.fast
    history: list[QAPair] = []
    if search_input.config_metadata:
        for item in search_input.config_metadata.get("history_pairs", []):
            history.append(QAPair.model_validate(item))
    cfg = RagPipelineConfig.from_profile(profile)
    # Tests that mutate settings.max_context_length on a local_fixture profile need
    # the budget to track that value (oversized-question / no-fit contracts).
    if profile.tokenizer_name == "wordlevel_whitespace":
        raw_ctx = getattr(settings, "max_context_length", profile.context_tokens)
        if isinstance(raw_ctx, int) and raw_ctx != profile.context_tokens:
            from rag_solution.search.model_profile import local_fixture_profile

            cfg = RagPipelineConfig.from_profile(local_fixture_profile(raw_ctx))
    return (
        PipelineRequest(
            question=search_input.question,
            collection_id=search_input.collection_id,
            user_id=search_input.user_id,
            generation_mode=mode,
            config_metadata=search_input.config_metadata,
            history_pairs=history,
        ),
        cfg,
    )


def _raise_on_pipeline_failure(context: SearchContext) -> None:
    if not context.errors:
        return
    if any("Generation" in err or "generation" in err.lower() for err in context.errors):
        raise HTTPException(status_code=500, detail=context.errors[-1])
    raise HTTPException(status_code=500, detail=context.errors[-1])
