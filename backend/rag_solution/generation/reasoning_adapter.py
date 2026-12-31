"""Provider-native thinking / deep-mode adapter (#930)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rag_solution.search.model_profile import GenerationMode, ModelProfile
from rag_solution.search.thinking_channels import strip_thinking_channels, thinking_channel_incomplete


@dataclass(frozen=True)
class ProviderCompletion:
    """Normalized completion payload from a generation provider."""

    content: str
    reasoning_content: str | None = None
    raw: Any = None


class ReasoningAdapter:
    """Maps GenerationMode.deep onto provider-native thinking knobs."""

    def supports_deep(self, profile: ModelProfile) -> bool:
        return bool(profile.supports_thinking)

    def build_request_options(self, profile: ModelProfile, mode: GenerationMode) -> dict[str, object]:
        if mode != GenerationMode.deep or not profile.supports_thinking:
            return {}
        options: dict[str, object] = {
            "extra_body": {
                "chat_template_kwargs": {"enable_thinking": True},
            }
        }
        if profile.thinking_budget_tokens > 0:
            # Soft hint for servers that honor max thinking tokens via extra_body.
            extra = dict(options["extra_body"])  # type: ignore[arg-type]
            extra["thinking_budget_tokens"] = profile.thinking_budget_tokens
            options["extra_body"] = extra
        return options

    def extract_answer(self, raw: ProviderCompletion, profile: ModelProfile, mode: GenerationMode) -> str:
        del profile  # profile reserved for future provider-specific parsing
        content = (raw.content or "").strip()
        if mode == GenerationMode.deep and raw.reasoning_content:
            # SM-03: exhausted thinking with empty content is a generation error, not a blank answer.
            if not content:
                raise ValueError("Model exhausted thinking budget with empty answer")
            return content
        if thinking_channel_incomplete(content):
            raise ValueError("Model output contains incomplete thinking channel")
        return strip_thinking_channels(content).strip()
