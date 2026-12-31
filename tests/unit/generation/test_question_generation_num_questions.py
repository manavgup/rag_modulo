"""Acceptance: collection question generation supplies num_questions to the default template."""

import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from openai import AsyncOpenAI

from core.config import Settings
from rag_solution.generation.providers import openai as provider_module
from rag_solution.generation.providers.openai import OpenAILLM
from rag_solution.models.question import SuggestedQuestion
from rag_solution.schemas.llm_parameters_schema import LLMParametersInput
from rag_solution.schemas.prompt_template_schema import PromptTemplateBase
from rag_solution.services.prompt_template_service import PromptTemplateService
from rag_solution.services.question_service import QuestionService
from rag_solution.services.user_provider_service import UserProviderService

pytestmark = pytest.mark.unit

DOCUMENT_CHUNKS = [
    "Atlas Transit fiscal 2024 revenue was CAD 47.2 million. Operating costs fell across the Atlas Transit network.",
    "Atlas Transit fiscal 2023 revenue was CAD 39.8 million. Ridership grew across the Atlas Transit network.",
]
GENERATED_QUESTIONS = [
    "What was Atlas Transit fiscal 2024 revenue?",
    "What was Atlas Transit fiscal 2023 revenue?",
    "How did Atlas Transit operating costs change?",
    "How did Atlas Transit ridership grow?",
    "What revenue did Atlas Transit report?",
]
CONFIGURED_QUESTION_COUNT = 5


@pytest.fixture
def default_question_template() -> PromptTemplateBase:
    """Capture the real default question template from user initialization."""
    service = UserProviderService.__new__(UserProviderService)
    service.prompt_template_service = Mock()
    service.prompt_template_service.create_template.side_effect = lambda template: template
    created = service._create_default_question_template(uuid4())
    return PromptTemplateBase(
        name=created.name,
        user_id=created.user_id,
        template_type=created.template_type,
        system_prompt=created.system_prompt,
        template_format=created.template_format,
        input_variables=created.input_variables,
    )


@pytest.fixture
def openai_provider(monkeypatch: pytest.MonkeyPatch) -> tuple[OpenAILLM, list[str]]:
    """Real OpenAI provider formatting against a local HTTP stub. No WatsonX."""
    requests: list[str] = []

    def make_client(**kwargs: str) -> AsyncOpenAI:
        async def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            prompt = payload["messages"][0]["content"]
            requests.append(prompt)
            return httpx.Response(
                200,
                json={
                    "id": "local-generation",
                    "object": "chat.completion",
                    "created": 0,
                    "model": payload["model"],
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "\n".join(GENERATED_QUESTIONS)},
                            "finish_reason": "stop",
                        }
                    ],
                },
            )

        return AsyncOpenAI(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    monkeypatch.setattr(provider_module, "AsyncOpenAI", make_client)
    provider = OpenAILLM.__new__(OpenAILLM)
    provider._get_provider_config = Mock(
        return_value=SimpleNamespace(
            id=uuid4(), api_key="local-generation", org_id=None, base_url="http://127.0.0.1:8081/v1"
        )
    )
    provider.llm_model_service = Mock()
    provider._initialize_default_models = Mock()
    monkeypatch.setattr(provider_module, "OpenAI", Mock())
    provider.initialize_client()
    provider._model_id = "Qwen/Qwen3-1.7B"
    provider._ensure_client = Mock()
    provider._get_generation_params = Mock(return_value={"max_tokens": 64})
    provider.prompt_template_service = PromptTemplateService(Mock())
    return provider, requests


def _settings() -> Mock:
    settings = Mock(spec=Settings)
    settings.llm_concurrency = 1
    settings.max_questions_per_collection = 15
    settings.max_chunks_for_questions = 8
    settings.cot_question_ratio = 0.4
    settings.max_context_length = 4000
    settings.max_new_tokens = 500
    return settings


def _parameters(user_id) -> LLMParametersInput:
    return LLMParametersInput(
        user_id=user_id,
        name="local",
        description="local",
        temperature=0.0,
        max_new_tokens=64,
        top_p=0.9,
        top_k=20,
        repetition_penalty=1.1,
    )


@pytest.mark.asyncio
async def test_cot_generation_formats_default_template_with_num_questions(
    openai_provider: tuple[OpenAILLM, list[str]], default_question_template: PromptTemplateBase
) -> None:
    provider, requests = openai_provider
    service = QuestionService(Mock(), _settings())
    user_id = uuid4()
    stats: dict = {}

    result = await service._generate_cot_questions(
        DOCUMENT_CHUNKS,
        provider,
        user_id,
        default_question_template,
        _parameters(user_id),
        CONFIGURED_QUESTION_COUNT,
        stats,
    )

    assert stats["cot_questions_generated"] > 0
    assert result
    assert requests
    assert all("Generate " in prompt and " specific questions" in prompt for prompt in requests)
    assert all("{num_questions}" not in prompt for prompt in requests)
    assert all("Atlas Transit" in prompt for prompt in requests)


@pytest.mark.asyncio
async def test_suggest_questions_for_collection_returns_configured_number(
    openai_provider: tuple[OpenAILLM, list[str]], default_question_template: PromptTemplateBase
) -> None:
    provider, requests = openai_provider
    service = QuestionService(Mock(), _settings())
    service._question_repository = Mock()
    service._question_repository.get_questions_by_collection.return_value = []

    def store_questions(collection_id, questions):
        return [
            SuggestedQuestion(id=uuid4(), collection_id=collection_id, question=item.question) for item in questions
        ]

    service._question_repository.create_questions.side_effect = store_questions
    service._provider_factory = Mock()
    service._provider_factory.get_provider.return_value = provider

    user_id = uuid4()
    collection_id = uuid4()
    stored = await service.suggest_questions(
        texts=DOCUMENT_CHUNKS,
        collection_id=collection_id,
        user_id=user_id,
        provider_name="openai",
        template=default_question_template,
        parameters=_parameters(user_id),
        num_questions=CONFIGURED_QUESTION_COUNT,
    )

    assert len(stored) == CONFIGURED_QUESTION_COUNT
    assert [item.question for item in stored] == GENERATED_QUESTIONS[:CONFIGURED_QUESTION_COUNT]
    assert requests
    assert all("{num_questions}" not in prompt for prompt in requests)
    assert any("Generate " in prompt and " specific questions" in prompt for prompt in requests)
