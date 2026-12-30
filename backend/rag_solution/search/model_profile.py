"""Model profile and prompt budget knobs for the target search pipeline."""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING

from pydantic import UUID4, BaseModel, ConfigDict

from core.custom_exceptions import ConfigurationError

if TYPE_CHECKING:
    from core.config import Settings


class GenerationMode(str, Enum):
    fast = "fast"
    deep = "deep"


_DEFAULT_ANSWER_TOKENS = 1024
_DEFAULT_HISTORY_TOKENS = 2048

PROFILE_QWEN3_LOCAL_E2E = "qwen3_local_e2e"
PROFILE_LOCAL_FIXTURE = "local_fixture"


class ModelProfile(BaseModel):
    """Tokenizer-accurate context budget for one generation request."""

    model_config = ConfigDict(extra="forbid")

    model_id: str
    tokenizer_name: str
    context_tokens: int
    answer_tokens: int
    history_tokens: int
    supports_thinking: bool = False
    thinking_budget_tokens: int = 0

    def validate_budget(self) -> None:
        if self.context_tokens <= 0:
            raise ConfigurationError("context_tokens must be positive")
        if self.answer_tokens < 0 or self.history_tokens < 0 or self.thinking_budget_tokens < 0:
            raise ConfigurationError("budget fields must be non-negative")
        fixed = self.answer_tokens + self.thinking_budget_tokens + self.history_tokens
        if fixed >= self.context_tokens:
            raise ConfigurationError("ModelProfile leaves no room for document chunks")
        if self.thinking_budget_tokens > 0 and not self.supports_thinking:
            raise ConfigurationError("thinking_budget_tokens requires supports_thinking")

    @classmethod
    def for_user_model(
        cls,
        user_id: UUID4,
        collection_id: UUID4,
        settings: Settings | None = None,
    ) -> ModelProfile:
        """Load the generation profile for a user/collection search request."""
        del user_id, collection_id  # v1: single configured profile
        if settings is None:
            from core.config import get_settings

            settings = get_settings()
        return profile_from_settings(settings)


_DEFAULT_QWEN_TOKENIZER = "Qwen/Qwen3-1.7B"

QWEN3_LOCAL_E2E_PROFILE = ModelProfile(
    model_id="Qwen/Qwen3-1.7B",
    # HuggingFace id by default — /models/tokenizer only exists in cloud-e2e images.
    tokenizer_name=_DEFAULT_QWEN_TOKENIZER,
    context_tokens=16_384,
    answer_tokens=_DEFAULT_ANSWER_TOKENS,
    history_tokens=_DEFAULT_HISTORY_TOKENS,
    # Keep False until llama.cpp b13735 + Qwen3-1.7B deep mode is verified locally.
    supports_thinking=False,
    thinking_budget_tokens=0,
)


def local_fixture_profile(context_tokens: int = 2048) -> ModelProfile:
    """Whitespace-tokenizer profile for unit/acceptance harnesses only."""
    context = max(int(context_tokens), 256)
    return ModelProfile(
        model_id="local-fixture",
        tokenizer_name="wordlevel_whitespace",
        context_tokens=context,
        answer_tokens=min(_DEFAULT_ANSWER_TOKENS, max(context // 4, 64)),
        history_tokens=min(_DEFAULT_HISTORY_TOKENS, max(context // 2, 128)),
        supports_thinking=False,
        thinking_budget_tokens=0,
    )



def tokenizer_name_from_settings(settings: object) -> str:
    """Resolve generation tokenizer: settings override, else HuggingFace Qwen3 id."""
    raw = getattr(settings, "search_tokenizer_name", None)
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return _DEFAULT_QWEN_TOKENIZER


def qwen3_profile_from_settings(settings: object) -> ModelProfile:
    """Qwen3 profile with tokenizer_name from SEARCH_TOKENIZER_NAME (or default HF id)."""
    return QWEN3_LOCAL_E2E_PROFILE.model_copy(update={"tokenizer_name": tokenizer_name_from_settings(settings)})


def resolve_profile_name(settings: object) -> str:
    """Return the configured profile name; default to Qwen for production settings."""
    raw = getattr(settings, "search_model_profile", None)
    if not isinstance(raw, str) or not raw.strip():
        return PROFILE_QWEN3_LOCAL_E2E
    return raw.strip().lower()


def profile_from_settings(settings: Settings) -> ModelProfile:
    """Map application settings to an explicit ModelProfile (search path)."""
    name = resolve_profile_name(settings)
    if name in {PROFILE_LOCAL_FIXTURE, "local-fixture", "fixture", "test"}:
        context = getattr(settings, "max_context_length", 2048)
        return local_fixture_profile(int(context) if isinstance(context, int) else 2048)
    if name in {PROFILE_QWEN3_LOCAL_E2E, "qwen3", "qwen"}:
        return qwen3_profile_from_settings(settings)
    raise ConfigurationError(f"Unknown SEARCH_MODEL_PROFILE: {name!r}")


def profile_for_runtime(settings: object | None) -> ModelProfile:
    """Resolve profile from a Settings-like object or SimpleNamespace (tests)."""
    if settings is None:
        from core.config import get_settings

        return profile_from_settings(get_settings())
    name = resolve_profile_name(settings)
    if name in {PROFILE_LOCAL_FIXTURE, "local-fixture", "fixture", "test"}:
        raw_ctx = getattr(settings, "max_context_length", 2048)
        max_ctx = raw_ctx if isinstance(raw_ctx, int) else 2048
        profile = local_fixture_profile(max_ctx)
    elif name in {PROFILE_QWEN3_LOCAL_E2E, "qwen3", "qwen"}:
        profile = qwen3_profile_from_settings(settings)
        # Optional per-model thinking knobs from settings when present (ignore Mock attrs).
        supports = getattr(settings, "supports_thinking", None)
        budget = getattr(settings, "thinking_budget_tokens", None)
        updates: dict[str, object] = {}
        if isinstance(supports, bool):
            updates["supports_thinking"] = supports
        if isinstance(budget, int):
            updates["thinking_budget_tokens"] = budget
        if updates:
            profile = profile.model_copy(update=updates)
    else:
        raise ConfigurationError(f"Unknown SEARCH_MODEL_PROFILE: {name!r}")
    profile.validate_budget()
    return profile


def reserved_output_tokens(profile: ModelProfile, mode: GenerationMode) -> int:
    """Tokens reserved for model output (answer + optional thinking)."""
    thinking = profile.thinking_budget_tokens if mode == GenerationMode.deep and profile.supports_thinking else 0
    return profile.answer_tokens + thinking


def count_text_tokens(tokenizer: object, text: str) -> int:
    """Count tokens using the generation tokenizer adapter."""
    if hasattr(tokenizer, "apply_chat_template"):
        try:
            rendered = tokenizer.apply_chat_template(
                [{"role": "user", "content": text}],
                tokenize=False,
                add_generation_prompt=True,
            )
            return len(tokenizer.encode(rendered, add_special_tokens=False))
        except (TypeError, ValueError, AttributeError):
            pass
    if hasattr(tokenizer, "encode") and not hasattr(tokenizer, "apply_chat_template"):
        encoded = tokenizer.encode(text)
        if hasattr(encoded, "ids"):
            return len(encoded.ids)
        return len(encoded)
    if hasattr(tokenizer, "encode"):
        return len(tokenizer.encode(text, add_special_tokens=False))
    raise TypeError("Unsupported tokenizer type")


def question_exceeds_profile_context(
    profile: ModelProfile, tokenizer: object, question: str, mode: GenerationMode
) -> bool:
    """True when the user question alone cannot fit with reserved output."""
    reserved = reserved_output_tokens(profile, mode)
    overhead = 32  # template literals / system stub
    return count_text_tokens(tokenizer, question) + reserved + overhead > profile.context_tokens
