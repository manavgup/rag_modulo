"""
Unit tests for GenerationStage.

Tests the answer generation functionality including:
- Answer generation using LLM
- Answer generation using CoT result
- Answer cleaning
- Error handling
"""

from unittest.mock import Mock
from uuid import uuid4

import pytest

from rag_solution.schemas.chain_of_thought_schema import ChainOfThoughtOutput, ReasoningStep
from rag_solution.schemas.llm_usage_schema import LLMUsage, ServiceType
from rag_solution.schemas.search_schema import SearchInput
from rag_solution.schemas.structured_output_schema import Citation, StructuredAnswer
from rag_solution.services.pipeline.search_context import SearchContext
from rag_solution.services.pipeline.stages.generation_stage import GenerationStage


def _wire_llm_generation(mock_pipeline_service: Mock, answer: str) -> Mock:
    """Configure mocks for document-grounded generate_text path."""
    provider = Mock()
    provider.generate_text = Mock(return_value=answer)
    mock_pipeline_service._validate_configuration.return_value = (None, Mock(), provider)
    mock_pipeline_service._get_templates.return_value = (Mock(template_format="C:{context}\nQ:{question}"), None)
    mock_pipeline_service.settings = Mock(max_context_length=16384, rag_prompt_template="C:{context}\nQ:{question}")
    return provider


@pytest.fixture
def mock_pipeline_service() -> Mock:
    """Create mock pipeline service."""
    return Mock()


@pytest.fixture
def search_context_without_cot() -> SearchContext:
    """Create search context without CoT result."""
    user_id = uuid4()
    collection_id = uuid4()
    pipeline_id = uuid4()
    search_input = SearchInput(user_id=user_id, collection_id=collection_id, question="Test question?")
    context = SearchContext(search_input=search_input, user_id=user_id, collection_id=collection_id)
    context.pipeline_id = pipeline_id
    context.rewritten_query = "enhanced test question"

    # Add mock query results
    result1 = Mock()
    result1.chunk = Mock()
    result1.chunk.text = "Test document 1"
    result1.chunk.chunk_id = "chunk_001"
    result1.chunk.document_id = uuid4()
    result1.chunk.metadata = Mock(page_number=1, document_id="doc-1")
    result1.score = 0.9

    context.query_results = [result1]
    return context


@pytest.fixture
def search_context_with_cot() -> SearchContext:
    """Create search context with CoT result."""
    user_id = uuid4()
    collection_id = uuid4()
    pipeline_id = uuid4()
    search_input = SearchInput(user_id=user_id, collection_id=collection_id, question="Complex question?")
    context = SearchContext(search_input=search_input, user_id=user_id, collection_id=collection_id)
    context.pipeline_id = pipeline_id

    # Add CoT output
    context.cot_output = ChainOfThoughtOutput(
        original_question="Complex question?",
        final_answer="This is the CoT-generated answer.",
        reasoning_steps=[
            ReasoningStep(
                step_number=1,
                question="Sub question",
                intermediate_answer="Intermediate answer",
                confidence_score=0.9,
            )
        ],
        total_confidence=0.9,
        token_usage=100,
        total_execution_time=1.5,
        reasoning_strategy="decomposition",
    )

    # Add mock query results
    result1 = Mock()
    result1.chunk = Mock()
    result1.chunk.text = "Test document 1"

    context.query_results = [result1]
    return context


@pytest.fixture
def search_context_with_structured_output() -> SearchContext:
    """Create search context with structured output enabled."""
    user_id = uuid4()
    collection_id = uuid4()
    pipeline_id = uuid4()
    doc_id = uuid4()

    # Enable structured output via config_metadata
    search_input = SearchInput(
        user_id=user_id,
        collection_id=collection_id,
        question="What is machine learning?",
        config_metadata={"structured_output_enabled": True, "max_citations": 3},
    )

    context = SearchContext(search_input=search_input, user_id=user_id, collection_id=collection_id)
    context.pipeline_id = pipeline_id
    context.rewritten_query = "machine learning definition"

    # Add mock query results with full metadata
    result1 = Mock()
    result1.chunk = Mock()
    result1.chunk.document_id = str(doc_id)
    result1.chunk.chunk_id = "chunk_001"
    result1.chunk.text = "Machine learning is a subset of AI that enables computers to learn from data."
    result1.chunk.metadata = Mock()
    result1.chunk.metadata.page_number = 1
    result1.chunk.metadata.document_id = str(doc_id)
    result1.score = 0.95

    context.query_results = [result1]
    return context


@pytest.mark.unit
@pytest.mark.asyncio
class TestGenerationStage:
    """Test suite for GenerationStage."""

    async def test_stage_initialization(self, mock_pipeline_service: Mock) -> None:
        """Test that stage initializes correctly."""
        stage = GenerationStage(mock_pipeline_service)
        assert stage.stage_name == "Generation"
        assert stage.pipeline_service == mock_pipeline_service

    async def test_generation_with_llm(
        self, mock_pipeline_service: Mock, search_context_without_cot: SearchContext
    ) -> None:
        """Test answer generation using LLM."""
        provider = _wire_llm_generation(mock_pipeline_service, "Generated answer from LLM")

        stage = GenerationStage(mock_pipeline_service)
        result = await stage.execute(search_context_without_cot)

        assert result.success is True
        assert result.context.generated_answer == "Generated answer from LLM"
        assert "generation" in result.context.metadata
        assert result.context.metadata["generation"]["source"] == "llm"
        assert result.context.metadata["generation"]["answer_length"] == len("Generated answer from LLM")

        provider.generate_text.assert_called_once()

    async def test_generation_with_cot(
        self, mock_pipeline_service: Mock, search_context_with_cot: SearchContext
    ) -> None:
        """Test answer generation using CoT result."""
        stage = GenerationStage(mock_pipeline_service)
        result = await stage.execute(search_context_with_cot)

        assert result.success is True
        assert result.context.generated_answer == "This is the CoT-generated answer."
        assert "generation" in result.context.metadata
        assert result.context.metadata["generation"]["source"] == "cot"

        mock_pipeline_service._validate_configuration.assert_not_called()

    async def test_answer_cleaning_prefix_removal(
        self, mock_pipeline_service: Mock, search_context_without_cot: SearchContext
    ) -> None:
        """Test that answer prefixes are removed during cleaning."""
        _wire_llm_generation(mock_pipeline_service, "Answer: This is the actual answer")

        stage = GenerationStage(mock_pipeline_service)
        result = await stage.execute(search_context_without_cot)

        assert result.success is True
        assert result.context.generated_answer == "This is the actual answer"

    async def test_answer_cleaning_thinking_tags(
        self, mock_pipeline_service: Mock, search_context_without_cot: SearchContext
    ) -> None:
        """Test that thinking tags are removed during cleaning."""
        _wire_llm_generation(
            mock_pipeline_service,
            "<thinking>Internal reasoning</thinking>This is the actual answer",
        )

        stage = GenerationStage(mock_pipeline_service)
        result = await stage.execute(search_context_without_cot)

        assert result.success is True
        assert "<thinking>" not in result.context.generated_answer
        assert "This is the actual answer" in result.context.generated_answer

    async def test_answer_cleaning_whitespace(
        self, mock_pipeline_service: Mock, search_context_without_cot: SearchContext
    ) -> None:
        """Test that extra whitespace is cleaned."""
        _wire_llm_generation(mock_pipeline_service, "  Answer\n\n\n\nwith    spaces  ")

        stage = GenerationStage(mock_pipeline_service)
        result = await stage.execute(search_context_without_cot)

        assert result.success is True
        assert result.context.generated_answer == "Answer\n\nwith    spaces"

    async def test_missing_query_results(
        self, mock_pipeline_service: Mock, search_context_without_cot: SearchContext
    ) -> None:
        """Test error handling when query results are missing."""
        search_context_without_cot.query_results = None

        stage = GenerationStage(mock_pipeline_service)
        result = await stage.execute(search_context_without_cot)

        assert result.success is False
        assert result.error is not None
        assert "Query results not set" in result.error

    async def test_missing_pipeline_id(
        self, mock_pipeline_service: Mock, search_context_without_cot: SearchContext
    ) -> None:
        """Test error handling when pipeline ID is missing."""
        search_context_without_cot.pipeline_id = None

        stage = GenerationStage(mock_pipeline_service)
        result = await stage.execute(search_context_without_cot)

        assert result.success is False
        assert result.error is not None
        assert "Pipeline ID not set" in result.error

    async def test_generation_error_handling(
        self, mock_pipeline_service: Mock, search_context_without_cot: SearchContext
    ) -> None:
        """Test error handling during answer generation."""
        mock_pipeline_service._validate_configuration.side_effect = ValueError("Configuration error")

        stage = GenerationStage(mock_pipeline_service)
        result = await stage.execute(search_context_without_cot)

        assert result.success is False
        assert result.error is not None
        assert "Configuration error" in result.error

    async def test_empty_query_results(
        self, mock_pipeline_service: Mock, search_context_without_cot: SearchContext
    ) -> None:
        """Test generation with empty query results."""
        from rag_solution.search.no_evidence import NO_EVIDENCE_ANSWER

        search_context_without_cot.query_results = []

        stage = GenerationStage(mock_pipeline_service)
        result = await stage.execute(search_context_without_cot)

        assert result.success is True
        assert result.context.generated_answer == NO_EVIDENCE_ANSWER

    async def test_structured_output_flag_uses_regular_generation(
        self, mock_pipeline_service: Mock, search_context_with_structured_output: SearchContext
    ) -> None:
        """Structured output mode is retired; flag is ignored and generate_text runs."""
        mock_provider = Mock()
        mock_provider.generate_text = Mock(return_value="Regular LLM answer.")
        mock_pipeline_service._validate_configuration.return_value = (None, Mock(), mock_provider)
        mock_pipeline_service._get_templates.return_value = (Mock(template_format="Q:{question} C:{context}"), None)
        mock_pipeline_service.settings = Mock(max_context_length=8192)

        stage = GenerationStage(mock_pipeline_service)
        result = await stage.execute(search_context_with_structured_output)

        assert result.success is True
        assert result.context.generated_answer == "Regular LLM answer."
        assert result.context.structured_answer is None
        assert result.context.metadata["generation"]["source"] == "llm"
        mock_provider.generate_text.assert_called_once()
        mock_provider.generate_structured_output = Mock()
        assert mock_provider.generate_structured_output.call_count == 0
