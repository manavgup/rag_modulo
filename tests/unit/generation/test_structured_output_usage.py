"""Successful structured RAG answers must retain citations and valid usage attribution."""

import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from rag_solution.generation.providers import watsonx as watsonx_module
from rag_solution.generation.providers.anthropic import AnthropicLLM
from rag_solution.generation.providers.openai import OpenAILLM
from rag_solution.generation.providers.watsonx import WatsonXLLM
from rag_solution.schemas.llm_usage_schema import ServiceType
from rag_solution.schemas.structured_output_schema import StructuredAnswer, StructuredOutputConfig

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("provider_class", [OpenAILLM, AnthropicLLM, WatsonXLLM])
def test_structured_answer_preserves_citation_and_search_usage(
    provider_class: type[OpenAILLM] | type[AnthropicLLM] | type[WatsonXLLM], monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, doc_id = uuid4(), uuid4()
    quote = "Atlas Transit reported fiscal 2024 revenue of CAD 47.2 million."
    data = {
        "answer": "CAD 47.2 million",
        "confidence": 0.9,
        "citations": [
            {
                "document_id": str(doc_id),
                "title": "Atlas Transit 2024",
                "excerpt": quote,
                "page_number": 1,
                "chunk_id": "atlas-2024-chunk",
                "relevance_score": 0.9,
            }
        ],
    }
    documents = [
        {
            "id": str(doc_id),
            "title": "Atlas Transit 2024",
            "content": quote,
            "page_number": 1,
            "chunk_id": "atlas-2024-chunk",
        }
    ]
    provider = provider_class.__new__(provider_class)
    provider._ensure_client = Mock()
    provider._model_id = "test-only-model"
    provider._get_generation_params = Mock(return_value={"max_tokens": 256})
    provider._usage_history = []
    provider.logger = Mock()

    if isinstance(provider, OpenAILLM):
        provider.client = Mock()
        response = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(data)))],
            usage=SimpleNamespace(prompt_tokens=51, completion_tokens=23, total_tokens=74),
        )
        create = provider.client.chat.completions.create
        create.return_value = response
    elif isinstance(provider, AnthropicLLM):
        provider.client = Mock()
        response = SimpleNamespace(
            content=[SimpleNamespace(type="tool_use", name="provide_structured_answer", input=data)],
            usage=SimpleNamespace(input_tokens=51, output_tokens=23),
        )
        create = provider.client.messages.create
        create.return_value = response
    else:
        # Real provider fallback estimator; no tokenizer downloads or model API.
        monkeypatch.setattr(watsonx_module, "TIKTOKEN_AVAILABLE", False)
        model = Mock(model_id="test-only-model")
        provider._get_model = Mock(return_value=model)
        create = model.chat
        create.return_value = {"choices": [{"message": {"content": json.dumps(data)}}]}

    answer, usage = provider.generate_structured_output(
        user_id, "What is the fiscal 2024 revenue?", documents, StructuredOutputConfig(enabled=True)
    )
    assert answer == StructuredAnswer.model_validate(data)
    assert usage.service_type is ServiceType.SEARCH
    assert usage.user_id == str(user_id)
    assert usage.model_name == "test-only-model"
    assert usage.total_tokens == usage.prompt_tokens + usage.completion_tokens
    if not isinstance(provider, WatsonXLLM):
        assert (usage.prompt_tokens, usage.completion_tokens, usage.total_tokens) == (51, 23, 74)
    assert provider.get_recent_usage() == [usage]
    stats = provider.get_total_usage()
    assert stats.total_calls == 1
    assert stats.by_service == {ServiceType.SEARCH: usage.total_tokens}
    assert stats.by_model == {"test-only-model": usage.total_tokens}
    create.assert_called_once()
