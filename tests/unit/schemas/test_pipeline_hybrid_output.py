"""Hybrid pipelines with NULL metadata must still load as output."""

import pytest

from rag_solution.schemas.pipeline_schema import PipelineConfigOutput, RetrieverType

pytestmark = pytest.mark.unit


def test_hybrid_output_allows_null_config_metadata() -> None:
    output = PipelineConfigOutput.model_validate(
        {
            "id": "11111111-1111-4111-8111-111111111111",
            "user_id": "22222222-2222-4222-8222-222222222222",
            "collection_id": None,
            "provider_id": "33333333-3333-4333-8333-333333333333",
            "name": "Default Pipeline",
            "embedding_model": "text-embedding-3-small",
            "retriever": RetrieverType.HYBRID,
            "config_metadata": None,
            "created_at": "2026-01-01T00:00:00",
            "updated_at": "2026-01-01T00:00:00",
        }
    )
    assert output.retriever == RetrieverType.HYBRID
    assert output.config_metadata is None
