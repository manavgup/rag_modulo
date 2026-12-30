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

        metadata = dict(request.config_metadata or {})
        metadata.setdefault("cot_enabled", False)
        metadata["generation_mode"] = request.generation_mode.value
        if request.history_pairs:
            metadata["history_pairs"] = [pair.model_dump() for pair in request.history_pairs]
        search_input = SearchInput(
            question=request.question,
            collection_id=request.collection_id,
            user_id=request.user_id,
            config_metadata=metadata,
            generation_mode=request.generation_mode,
        )

        started = time.perf_counter()
        context = SearchContext(
            search_input=search_input,
            user_id=request.user_id,
            collection_id=request.collection_id,
        )
        context.rewritten_query = request.question
        stages = [
            PipelineResolutionStage(self.pipeline_service),
            FollowUpRewriteStage(self.pipeline_service),
            RetrievalStage(self.pipeline_service),
        ]
        if cfg.rerank and cfg.rerank.enabled:
            stages.append(RerankingStage(self.pipeline_service))
        stages.append(GenerationStage(self.pipeline_service))

        executor = PipelineExecutor(stages=stages)
        result_context = await executor.execute(context)
        _raise_on_pipeline_failure(result_context)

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


def build_pipeline_request_from_search_input(
    search_input: SearchInput, settings: Settings
) -> tuple[PipelineRequest, RagPipelineConfig]:
    profile = profile_for_runtime(settings)
    mode = search_input.generation_mode or GenerationMode.fast
    history: list[QAPair] = []
    if search_input.config_metadata:
        for item in search_input.config_metadata.get("history_pairs", []):
            history.append(QAPair.model_validate(item))
    return (
        PipelineRequest(
            question=search_input.question,
            collection_id=search_input.collection_id,
            user_id=search_input.user_id,
            generation_mode=mode,
            config_metadata=search_input.config_metadata,
            history_pairs=history,
        ),
        RagPipelineConfig.from_profile(profile),
    )


def _raise_on_pipeline_failure(context: SearchContext) -> None:
    if not context.errors:
        return
    if any("Generation" in err or "generation" in err.lower() for err in context.errors):
        raise HTTPException(status_code=500, detail=context.errors[-1])
    raise HTTPException(status_code=500, detail=context.errors[-1])
