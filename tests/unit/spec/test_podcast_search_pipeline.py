"""Acceptance: podcast retrieval uses SearchPipeline and still produces a script."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch
from uuid import uuid4

import pytest

from core.config import Settings
from core.custom_exceptions import NotFoundError
from rag_solution.schemas.podcast_schema import (
    PodcastDuration,
    PodcastGenerationInput,
    PodcastScriptGenerationInput,
    VoiceSettings,
)
from rag_solution.services.pipeline_service import PipelineService
from rag_solution.services.podcast_service import PodcastService
from rag_solution.utils.script_parser import PodcastScriptParser
from vectordbs.data_types import DocumentChunk, DocumentChunkMetadata, QueryResult, Source

pytestmark = pytest.mark.unit

CHUNK_TEXTS = [
    "Atlas Bank FY2024 net income was CAD 10 million after credit losses.",
    "Atlas Bank FY2025 net income was CAD 14 million as lending grew.",
    "Atlas Bank CET1 capital ratio stayed above 13 percent in both years.",
    "Atlas Bank opened 12 new branches and hired 300 people in 2025.",
    "Atlas Bank deposit growth funded the commercial loan book expansion.",
    "Atlas Bank risk committee reviewed liquidity coverage every quarter.",
]


def _chunk_results() -> list[QueryResult]:
    results: list[QueryResult] = []
    for index, text in enumerate(CHUNK_TEXTS):
        doc_id = str(uuid4())
        results.append(
            QueryResult(
                chunk=DocumentChunk(
                    chunk_id=f"chunk-{index}",
                    text=text,
                    document_id=doc_id,
                    metadata=DocumentChunkMetadata(source=Source.PDF, page_number=index + 1, chunk_number=index),
                ),
                score=0.95 - (index * 0.01),
                document_id=doc_id,
                chunk_id=f"chunk-{index}",
            )
        )
    return results


def _pipeline_service() -> MagicMock:
    pipeline_service = MagicMock()
    pipeline_service.db = None
    pipeline_service.settings = Settings()
    pipeline_service.get_default_pipeline.return_value = SimpleNamespace(id=uuid4())
    pipeline_service.retrieve_documents_by_id.return_value = _chunk_results()
    pipeline_service.generate_document_metadata.return_value = []
    return pipeline_service


def _podcast_service(user_can_query: bool = True) -> tuple[PodcastService, MagicMock, MagicMock]:
    collection_id = uuid4()
    collection = Mock()
    collection.id = collection_id
    collection.name = "Atlas Reports"
    collection.files = [Mock(), Mock(), Mock()]

    collection_service = MagicMock()
    collection_service.get_collection.return_value = collection
    collection_service.user_can_query.return_value = user_can_query

    pipeline_service = _pipeline_service()
    search_service = MagicMock()
    search_service.pipeline_service = pipeline_service

    service = PodcastService(
        session=Mock(),
        collection_service=collection_service,
        search_service=search_service,
    )
    service.settings.podcast_min_documents = 1
    service.settings.podcast_retrieval_top_k_short = 10
    service.settings.podcast_retrieval_top_k_medium = 20
    service.settings.podcast_retrieval_top_k_long = 30
    service.settings.podcast_retrieval_top_k_extended = 50
    service.settings.search_model_profile = "local_fixture"
    service.settings.max_context_length = 4096
    return service, collection_service, pipeline_service


@pytest.mark.asyncio
async def test_podcast_retrieval_uses_search_pipeline_and_returns_chunk_text() -> None:
    service, collection_service, pipeline_service = _podcast_service()
    user_id = uuid4()
    collection_id = collection_service.get_collection.return_value.id
    podcast_input = PodcastGenerationInput(
        user_id=user_id,
        collection_id=collection_id,
        duration=PodcastDuration.SHORT,
        voice_settings=VoiceSettings(voice_id="alloy"),
        description="Atlas Bank earnings",
    )

    rag_results = await service._retrieve_content(podcast_input)

    collection_service.user_can_query.assert_called_with(user_id, collection_id)
    pipeline_service.retrieve_documents_by_id.assert_called()
    retrieve_kwargs = pipeline_service.retrieve_documents_by_id.call_args.kwargs
    assert retrieve_kwargs["collection_id"] == collection_id
    assert retrieve_kwargs["top_k"] == 10
    assert "Atlas Bank FY2024 net income" in rag_results
    assert "Atlas Bank FY2025 net income" in rag_results
    assert not hasattr(PipelineService, "execute_pipeline")


@pytest.mark.asyncio
async def test_podcast_generation_for_collection_produces_script() -> None:
    service, collection_service, pipeline_service = _podcast_service()
    user_id = uuid4()
    collection_id = collection_service.get_collection.return_value.id
    script_input = PodcastScriptGenerationInput(
        user_id=user_id,
        collection_id=collection_id,
        duration=PodcastDuration.SHORT,
        description="Atlas Bank earnings",
    )
    script_text = (
        "HOST: What changed in Atlas Bank earnings?\n"
        "EXPERT: Atlas Bank FY2024 net income was CAD 10 million after credit losses.\n"
        "HOST: And the next year?\n"
        "EXPERT: Atlas Bank FY2025 net income was CAD 14 million as lending grew.\n"
    )

    with patch("rag_solution.services.prompt_template_service.PromptTemplateService") as template_cls:
        template_cls.return_value.get_by_type.return_value = None
        with patch("rag_solution.services.podcast_service.LLMProviderFactory") as factory_cls:
            provider = Mock()
            provider.generate_text.return_value = script_text
            factory_cls.return_value.get_provider.return_value = provider

            output = await service.generate_script_only(script_input)

    pipeline_service.retrieve_documents_by_id.assert_called()
    assert "HOST:" in output.script_text
    assert "EXPERT:" in output.script_text
    assert "CAD 10 million" in output.script_text
    prompt_variables = provider.generate_text.call_args.kwargs["variables"]
    assert "Atlas Bank FY2024 net income" in prompt_variables["rag_results"]


@pytest.mark.asyncio
async def test_podcast_retrieval_denies_user_without_collection_access() -> None:
    service, collection_service, pipeline_service = _podcast_service(user_can_query=False)
    podcast_input = PodcastGenerationInput(
        user_id=uuid4(),
        collection_id=collection_service.get_collection.return_value.id,
        duration=PodcastDuration.SHORT,
        voice_settings=VoiceSettings(voice_id="alloy"),
    )

    with pytest.raises(NotFoundError):
        await service._retrieve_content(podcast_input)

    pipeline_service.retrieve_documents_by_id.assert_not_called()


def test_script_parser_accepts_markdown_speaker_labels() -> None:
    parsed = PodcastScriptParser().parse(
        "**HOST:** What was Atlas Bank FY2024 net income?\n"
        "**EXPERT:** Atlas Bank FY2024 net income was CAD 10 million after credit losses.\n"
    )
    assert len(parsed.script.turns) == 2
    assert parsed.script.turns[0].text.startswith("What was Atlas Bank")
    assert "CAD 10 million" in parsed.script.turns[1].text
