"""Pipeline retriever types must remain buildable via RetrieverFactory.

Regression guard for pipeline.test_pipeline and validate_pipeline paths, which pass
pipeline.retriever into RetrieverFactory.create_retriever.
"""

from unittest.mock import Mock

import pytest

from rag_solution.data_ingestion.ingestion import DocumentStore
from rag_solution.retrieval.factories import RetrieverFactory
from rag_solution.retrieval.retriever import (
    BaseRetriever,
    HybridRetriever,
    KeywordRetriever,
    VectorRetriever,
)
from rag_solution.schemas.pipeline_schema import RetrieverType


@pytest.mark.unit
@pytest.mark.parametrize("retriever_type", list(RetrieverType))
def test_create_retriever_accepts_all_pipeline_schema_retriever_types(retriever_type: RetrieverType) -> None:
    """Every RetrieverType in the pipeline API must construct a retriever instance."""
    document_store = Mock(spec=DocumentStore)
    config = {
        "type": retriever_type.value if hasattr(retriever_type, "value") else retriever_type,
        "vector_weight": 0.7,
    }
    retriever = RetrieverFactory.create_retriever(config, document_store)
    assert isinstance(retriever, BaseRetriever)

    expected_type = {
        RetrieverType.VECTOR: VectorRetriever,
        RetrieverType.KEYWORD: KeywordRetriever,
        RetrieverType.HYBRID: HybridRetriever,
    }[retriever_type]
    assert isinstance(retriever, expected_type)
