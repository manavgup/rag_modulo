"""Question generation must safely bridge synchronous provider batch APIs."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from openai import AsyncOpenAI

from core.config import Settings
from core.custom_exceptions import LLMProviderError
from rag_solution.generation.providers import openai as provider_module
from rag_solution.generation.providers.openai import OpenAILLM
from rag_solution.schemas.llm_parameters_schema import LLMParametersInput
from rag_solution.schemas.prompt_template_schema import PromptTemplateBase, PromptTemplateType
from rag_solution.services.prompt_template_service import PromptTemplateService
from rag_solution.services.question_service import QuestionService

pytestmark = pytest.mark.unit


@pytest.fixture
def provider_transport(monkeypatch: pytest.MonkeyPatch) -> tuple[OpenAILLM, list[AsyncOpenAI], list[str]]:
    clients: list[AsyncOpenAI] = []
    requests: list[str] = []
    loops: dict[int, asyncio.AbstractEventLoop] = {}

    def make_client(**kwargs: str) -> AsyncOpenAI:
        index = len(clients)

        async def handler(request: httpx.Request) -> httpx.Response:
            loop = asyncio.get_running_loop()
            if index in loops:
                assert loops[index] is loop
            loops[index] = loop
            payload = json.loads(request.content)
            requests.append(payload["messages"][0]["content"])
            if requests[-1].endswith("invalid request"):
                return httpx.Response(
                    400, json={"error": {"message": "test rejection", "type": "invalid_request_error"}}
                )
            return httpx.Response(
                200,
                json={
                    "id": "test-only-response",
                    "object": "chat.completion",
                    "created": 0,
                    "model": payload["model"],
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "What fact is stated?"},
                            "finish_reason": "stop",
                        }
                    ],
                },
            )

        client = AsyncOpenAI(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        clients.append(client)
        return client

    monkeypatch.setattr(provider_module, "AsyncOpenAI", make_client)
    provider = OpenAILLM.__new__(OpenAILLM)
    provider._get_provider_config = Mock(
        return_value=SimpleNamespace(id=uuid4(), api_key="test-only", org_id=None, base_url="http://test.invalid/v1")
    )
    provider.llm_model_service = Mock()
    provider._initialize_default_models = Mock()
    monkeypatch.setattr(provider_module, "OpenAI", Mock())
    provider.initialize_client()
    provider._model_id = "test-only-model"
    provider._ensure_client = Mock()
    provider._get_generation_params = Mock(return_value={"max_tokens": 64})
    provider.prompt_template_service = PromptTemplateService(Mock())
    return provider, clients, requests


@pytest.fixture
def question_template() -> PromptTemplateBase:
    # Use a prompt-only template so this regression is independent of #850.
    return PromptTemplateBase(
        name="question-test",
        user_id=uuid4(),
        template_type=PromptTemplateType.QUESTION_GENERATION,
        template_format="Generate questions: {prompt}",
        input_variables={"prompt": "Actual chunk"},
    )


@pytest.mark.asyncio
async def test_async_question_service_standard_and_cot_batches(
    provider_transport: tuple[OpenAILLM, list[AsyncOpenAI], list[str]], question_template: PromptTemplateBase
) -> None:
    provider, clients, requests = provider_transport
    settings = Mock(spec=Settings)
    settings.llm_concurrency = 1
    settings.max_questions_per_collection = 15
    settings.max_chunks_for_questions = 8
    settings.cot_question_ratio = 0.4
    service = QuestionService(Mock(), settings)
    user_id = uuid4()
    parameters = LLMParametersInput(
        user_id=user_id,
        name="test",
        description="test",
        temperature=0.1,
        max_new_tokens=64,
        top_p=0.9,
        top_k=20,
        repetition_penalty=1.1,
    )
    stats = {"successful_generations": 0, "failed_generations": 0}
    result = await service._generate_questions_from_texts(
        ["First chunk", "Second chunk"], provider, user_id, question_template, parameters, 12, stats
    )
    assert stats["successful_generations"] == 2
    assert stats["failed_generations"] == 0
    assert stats["cot_questions_generated"] == 3
    assert len(result) == 5
    assert requests[0].endswith("First chunk")
    assert requests[1].endswith("Second chunk")
    assert all("First chunk Second chunk" in request for request in requests[2:])
    assert len(clients) == 5
    assert all(client.is_closed() for client in clients)


def test_batch_repeated_calls_close_their_own_async_clients(
    provider_transport: tuple[OpenAILLM, list[AsyncOpenAI], list[str]], question_template: PromptTemplateBase
) -> None:
    provider, clients, requests = provider_transport
    # asyncio.run intentionally clears its thread's current loop. Isolate that
    # lifecycle from the test runner, while still exercising repeated sync calls.
    with ThreadPoolExecutor(max_workers=1) as pool:
        for _ in range(2):
            assert pool.submit(
                provider.generate_text, uuid4(), ["one", "two"], template=question_template
            ).result() == [
                "What fact is stated?",
                "What fact is stated?",
            ]
    assert len(requests) == 4
    assert len(clients) == 2
    assert all(client.is_closed() for client in clients)


def test_failed_batch_closes_async_client(
    provider_transport: tuple[OpenAILLM, list[AsyncOpenAI], list[str]], question_template: PromptTemplateBase
) -> None:
    provider, clients, requests = provider_transport
    with ThreadPoolExecutor(max_workers=1) as pool, pytest.raises(LLMProviderError, match="test rejection"):
        pool.submit(provider.generate_text, uuid4(), ["invalid request"], template=question_template).result()
    assert len(requests) == 1
    assert len(clients) == 1
    assert clients[0].is_closed()
