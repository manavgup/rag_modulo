import asyncio
import json
from typing import Any

import json_repair
import pydantic
from openai import OpenAI
from pydantic import BaseModel

from core.config import get_settings
from core.logging_utils import get_logger
from rag_solution.evaluation.metrics import AnswerRelevance, AnswerSimilarity, ContextRelevance, Faithfulness
from rag_solution.evaluation.prompts import (
    ANSWER_RELEVANCE_PROMPT_LLAMA3,
    ANSWER_SIMILARITY_EVALUATION_PROMPT_LLAMA3,
    CONTEXT_RELEVANCY_PROMPT_LLAMA3,
    FAITHFULNESS_PROMPT_LLAMA3,
)

logger = get_logger(__name__)

BASE_LLM_PARAMETERS = {
    "max_tokens": 200,
    "temperature": 0.2,
    "stop": ["-------", "\n-------\n"],
}


class ConfiguredTextClient:
    """OpenAI-compatible client for evaluation utilities without user context.

    A local endpoint takes precedence; remote access requires an explicit OpenAI API key.
    No fallback to an alternate provider occurs.
    """

    def __init__(self, parameters: dict[str, Any], model_id: str | None = None) -> None:
        settings = get_settings()
        if settings.llm_provider != "openai":
            raise ValueError("Evaluation requires an explicitly configured OpenAI-compatible generation provider")
        if not settings.openai_base_url and not settings.openai_api_key:
            raise ValueError("Configure OPENAI_BASE_URL for local evaluation or explicitly set OPENAI_API_KEY")
        self.base_url = settings.openai_base_url
        self.api_key = settings.openai_api_key or "local-generation"
        self.model_id = model_id or settings.rag_llm
        self.parameters = dict(parameters)

    def generate_text(self, prompt: str) -> str:
        with OpenAI(base_url=self.base_url, api_key=self.api_key, max_retries=0, timeout=60) as client:
            response = client.chat.completions.create(
                model=self.model_id,
                messages=[{"role": "user", "content": prompt}],
                **self.parameters,
            )
        content = response.choices[0].message.content
        if not content or not content.strip():
            raise ValueError("Configured generation endpoint returned no text")
        return content.strip()

    async def agenerate(self, prompt: str) -> str:
        return await asyncio.to_thread(self.generate_text, prompt)

    async def aclose_persistent_connection(self) -> None:
        """Calls own their HTTP clients; retained evaluator lifecycle interface."""
        return None


def get_schema(
    pydantic_object: pydantic.BaseModel | type[pydantic.BaseModel], empty: bool = False, json_output: bool = False
) -> str | dict:
    """Returns schema of the BaseModel"""
    if isinstance(pydantic_object, type):
        # Handle class type by getting schema directly
        # Check for v2 BaseModel first (has model_json_schema method)
        if hasattr(pydantic_object, "model_json_schema"):
            pydantic_model = pydantic_object.model_json_schema()
        # Check for v1 BaseModel (has schema method)
        elif hasattr(pydantic_object, "schema"):
            pydantic_model = pydantic_object.schema()
        else:
            raise ValueError("should be a valid pydantic_model class")
    else:
        # Handle instance types - check for available methods
        if hasattr(pydantic_object, "model_json_schema"):
            pydantic_model = pydantic_object.model_json_schema()
        elif hasattr(pydantic_object, "schema"):
            pydantic_model = pydantic_object.schema()
        else:
            raise ValueError("should be a valid pydantic_model instance")

    schema = dict(pydantic_model.items())
    reduced_schema = schema
    if "title" in reduced_schema:
        del reduced_schema["title"]
    if "type" in reduced_schema:
        del reduced_schema["type"]

    if empty:
        expected_schema = {key: None for key, value in reduced_schema.get("properties", {}).items()}
    else:
        expected_schema = {
            key: f"<{value.get('description', '') if isinstance(value, dict) and value.get('description') else ''}>"  # type: ignore[misc]
            for key, value in reduced_schema.get("properties", {}).items()
        }

    return expected_schema if json_output else json.dumps(expected_schema)


def init_llm(
    parameters: dict[str, Any] | None = None,
    model_id: str | None = None,
) -> ConfiguredTextClient:
    """Create the explicitly configured provider client."""
    return ConfiguredTextClient(parameters if parameters is not None else BASE_LLM_PARAMETERS, model_id)


def get_evaluator() -> ConfiguredTextClient:
    return init_llm(parameters=BASE_LLM_PARAMETERS)


# Base class for evaluators with a default LLM
class BaseEvaluator:
    def __init__(
        self,
        llm: ConfiguredTextClient | None = None,
        prompt: str | None = None,
        pydantic_model: BaseModel | type[BaseModel] | None = None,
    ) -> None:
        self.llm = llm or get_evaluator()
        self.prompt = prompt
        self.pydantic_model = pydantic_model

    def evaluate(self, inputs: dict) -> Any:
        if self.pydantic_model is None:
            raise ValueError("pydantic_model must be provided")
        schema = get_schema(self.pydantic_model)
        inputs = inputs | {"schema": schema}
        if self.prompt is None:
            raise ValueError("prompt must be provided")
        prompt = self.prompt.format(**inputs)
        generated_text = self.llm.generate_text(prompt)
        # Ensure we have a string for json_repair
        if isinstance(generated_text, list):
            generated_text = generated_text[0] if generated_text else ""
        return json_repair.repair_json(json_str=generated_text, return_objects=True)

    async def a_evaluate(self, inputs: dict[str, Any], llm: ConfiguredTextClient) -> Any:
        """
        Evaluates the provided inputs using the specified LLM.

        Args:
            inputs (Dict[str, Any]): The inputs to be formatted into the prompt.
            llm: configured generation utility.

        Returns:
            Any: The repaired JSON object from the generated text.
        """
        try:
            if self.pydantic_model is None:
                raise ValueError("pydantic_model must be provided")
            schema = get_schema(self.pydantic_model)
            inputs = {**inputs, "schema": schema}
            if self.prompt is None:
                raise ValueError("prompt must be provided")
            prompt = self.prompt.format(**inputs)

            generated_text = await llm.agenerate(prompt=prompt)
            if not generated_text:
                raise ValueError("Generated text is empty or missing.")

            return json_repair.repair_json(json_str=generated_text, return_objects=True)

        except Exception as e:
            raise RuntimeError(f"Failed to evaluate inputs: {e}") from e

    def batch_evaluate(self, inputs: list) -> list[Any]:
        if self.pydantic_model is None:
            raise ValueError("pydantic_model must be provided")
        if self.prompt is None:
            raise ValueError("prompt must be provided")

        all_outputs = []
        prompts = [
            self.prompt.format(**{**prompt_inputs, "schema": get_schema(self.pydantic_model)})
            for prompt_inputs in inputs
        ]
        result = [self.llm.generate_text(prompt) for prompt in prompts]

        for generated_text in result:
            try:
                final_json = json_repair.repair_json(json_str=generated_text, return_objects=True)
                if isinstance(final_json, list | str):
                    logger.warning(f"Output Parser during batch processing  [{final_json}]")
                    final_json = get_schema(self.pydantic_model, json_output=True, empty=True)
            except Exception as ex:
                logger.error(f"Output Parser Exception during batch processing for [{generated_text}] : {ex}")
                final_json = get_schema(self.pydantic_model, json_output=True, empty=True)

            all_outputs.append(final_json)

        return all_outputs


# Specific evaluator for Faithfulness
class FaithfulnessEvaluator(BaseEvaluator):
    def __init__(self) -> None:
        super().__init__(prompt=FAITHFULNESS_PROMPT_LLAMA3, pydantic_model=Faithfulness)
        self.scores = {"High": 1, "Medium": 0.5, "Low": 0}

    def evaluate_faithfulness(self, context: str, answer: str) -> Any:
        """Evaluate faithfulness with convenient parameter names."""
        result = self.evaluate(inputs={"context": context, "answer": answer})
        if isinstance(result, dict):
            result["score"] = self.scores.get(result.get("faithfulness_rate", ""), 0)
        return result

    async def a_evaluate_faithfulness(self, context: str, answer: str, llm: ConfiguredTextClient) -> Any:
        """Evaluate faithfulness asynchronously with convenient parameter names."""
        result = await self.a_evaluate(inputs={"context": context, "answer": answer}, llm=llm)
        if isinstance(result, dict):
            result["score"] = self.scores.get(result.get("faithfulness_rate", ""), 0)
        return result

    def batch_evaluate_faithfulness(self, inputs: list[dict[str, str]]) -> list[Any]:
        """Batch evaluate faithfulness with convenient input format."""
        # Convert list of dicts to the format expected by base class
        base_inputs = [{"context": item["context"], "answer": item["answer"]} for item in inputs]
        result = self.batch_evaluate(base_inputs)
        for item in result:
            if isinstance(item, dict):
                item["score"] = self.scores.get(item.get("faithfulness_rate", ""), 0)
        return result


# Specific evaluator for answer relevance
class AnswerRelevanceEvaluator(BaseEvaluator):
    def __init__(self) -> None:
        super().__init__(prompt=ANSWER_RELEVANCE_PROMPT_LLAMA3, pydantic_model=AnswerRelevance)
        self.scores = {"High": 1, "Medium": 0.5, "Low": 0}

    def evaluate_answer_relevance(self, question: str, answer: str) -> Any:
        """Evaluate answer relevance with convenient parameter names."""
        result = self.evaluate(inputs={"question": question, "answer": answer})
        if isinstance(result, dict):
            result["answer_relevance_score"] = self.scores.get(result.get("answer_relevance_rate", ""), 0)
        return result

    async def a_evaluate_answer_relevance(self, question: str, answer: str, llm: ConfiguredTextClient) -> Any:
        """Evaluate answer relevance asynchronously with convenient parameter names."""
        result = await self.a_evaluate(inputs={"question": question, "answer": answer}, llm=llm)
        if isinstance(result, dict):
            result["answer_relevance_score"] = self.scores.get(result.get("answer_relevance_rate", ""), 0)
        return result

    def batch_evaluate_answer_relevance(self, inputs: list[dict[str, str]]) -> list[Any]:
        """Batch evaluate answer relevance with convenient input format."""
        # Convert list of dicts to the format expected by base class
        base_inputs = [{"question": item["question"], "answer": item["answer"]} for item in inputs]
        result = self.batch_evaluate(base_inputs)
        for item in result:
            if isinstance(item, dict):
                item["answer_relevance_score"] = self.scores.get(item.get("answer_relevance_rate", ""), 0)
        return result


# Specific evaluator for answer similarity, reference answer is needed
class AnswerSimilarityEvaluator(BaseEvaluator):
    def __init__(self) -> None:
        super().__init__(prompt=ANSWER_SIMILARITY_EVALUATION_PROMPT_LLAMA3, pydantic_model=AnswerSimilarity)

    def evaluate_answer_similarity(self, question: str, answer: str, reference_answer: str) -> Any:
        """Evaluate answer similarity with convenient parameter names."""
        return self.evaluate(
            inputs={
                "question": question,
                "answer": answer,
                "reference_answer": reference_answer,
            }
        )

    def batch_evaluate_answer_similarity(self, inputs: list[dict[str, str]]) -> list[Any]:
        """Batch evaluate answer similarity with convenient input format."""
        # Convert list of dicts to the format expected by base class
        base_inputs = [
            {"question": item["question"], "answer": item["answer"], "reference_answer": item["reference_answer"]}
            for item in inputs
        ]
        return self.batch_evaluate(base_inputs)


# Specific evaluator for context relevancy, context and question is needed
class ContextRelevanceEvaluator(BaseEvaluator):
    def __init__(self) -> None:
        super().__init__(prompt=CONTEXT_RELEVANCY_PROMPT_LLAMA3, pydantic_model=ContextRelevance)
        self.scores = {"High": 1, "Medium": 0.5, "Low": 0}

    def evaluate_context_relevance(self, context: str, question: str) -> Any:
        """Evaluate context relevance with convenient parameter names."""
        result = self.evaluate(inputs={"context": context, "question": question})
        if isinstance(result, dict):
            result["context_relevance_score"] = self.scores.get(result.get("context_relevance_rate", ""), 0)
        return result

    async def a_evaluate_context_relevance(self, context: str, question: str, llm: ConfiguredTextClient) -> Any:
        """Evaluate context relevance asynchronously with convenient parameter names."""
        result = await self.a_evaluate(inputs={"context": context, "question": question}, llm=llm)
        if isinstance(result, dict):
            result["context_relevance_score"] = self.scores.get(result.get("context_relevance_rate", ""), 0)
        return result

    def batch_evaluate_context_relevance(self, inputs: list[dict[str, str]]) -> list[Any]:
        """Batch evaluate context relevance with convenient input format."""
        # Convert list of dicts to the format expected by base class
        base_inputs = [{"context": item["context"], "question": item["question"]} for item in inputs]
        result = self.batch_evaluate(base_inputs)
        for item in result:
            if isinstance(item, dict):
                item["context_relevance_score"] = self.scores.get(item.get("context_relevance_rate", ""), 0)
        return result
