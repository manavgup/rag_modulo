"""Regression for question templates on the actual provider formatting paths."""

from unittest.mock import Mock
from uuid import uuid4

import pytest

from core.custom_exceptions import ValidationError
from rag_solution.generation.providers.anthropic import AnthropicLLM
from rag_solution.generation.providers.openai import OpenAILLM
from rag_solution.schemas.prompt_template_schema import PromptTemplateBase, PromptTemplateType
from rag_solution.services.prompt_template_service import PromptTemplateService
from rag_solution.services.user_provider_service import UserProviderService

pytestmark = pytest.mark.unit


@pytest.fixture
def default_question_template() -> PromptTemplateBase:
    """Capture the real default template from user initialization without DB writes."""
    service = UserProviderService.__new__(UserProviderService)
    service.prompt_template_service = Mock()
    service.prompt_template_service.create_template.side_effect = lambda template: template
    return service._create_default_question_template(uuid4())


@pytest.fixture(params=[OpenAILLM, AnthropicLLM])
def provider(request: pytest.FixtureRequest) -> OpenAILLM | AnthropicLLM:
    """Use real provider formatting and real template formatting with no external I/O."""
    instance = request.param.__new__(request.param)
    instance.prompt_template_service = PromptTemplateService(Mock())
    return instance


def test_each_chunk_supplies_context_and_preserves_question_count(
    provider: OpenAILLM | AnthropicLLM, default_question_template: PromptTemplateBase
) -> None:
    chunks = [
        "Atlas Transit fiscal 2024 revenue CAD 47.2 million.",
        "Atlas Transit fiscal 2023 revenue CAD 39.8 million.",
    ]
    variables = {"num_questions": "3"}
    formatted = [provider._format_prompt(chunk, default_question_template, variables) for chunk in chunks]
    for i, result in enumerate(formatted):
        assert chunks[i] in result
        assert chunks[1 - i] not in result
        assert "Generate 3 specific questions" in result
    assert variables == {"num_questions": "3"}


def test_explicit_context_remains_authoritative(
    provider: OpenAILLM | AnthropicLLM, default_question_template: PromptTemplateBase
) -> None:
    variables = {"num_questions": "1", "context": "Explicit multi-document context."}
    output = provider._format_prompt("fallback chunk", default_question_template, variables)
    assert "Explicit multi-document context." in output
    assert "fallback chunk" not in output
    assert "Generate 1 specific questions" in output


def test_unrelated_template_still_requires_explicit_context(provider: OpenAILLM | AnthropicLLM) -> None:
    template = PromptTemplateBase(
        name="custom",
        user_id=uuid4(),
        template_type=PromptTemplateType.CUSTOM,
        template_format="{context}",
        input_variables={"context": "Other template context"},
    )
    with pytest.raises(ValidationError, match="Missing required variable: 'context'"):
        provider._format_prompt("fallback chunk", template, {})
