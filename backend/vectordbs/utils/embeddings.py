"""Shared embedding utilities for vector stores.

This module provides common embedding functionality used across all vector store implementations,
eliminating code duplication and ensuring consistent behavior.
"""

import hashlib
import json
import logging
import math
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import get_ident
from urllib.parse import urlsplit

import httpx
from openai import OpenAI, OpenAIError
from sqlalchemy.exc import SQLAlchemyError

from core.config import Settings
from core.custom_exceptions import LLMProviderError
from rag_solution.file_management.database import create_session_factory
from rag_solution.generation.providers.factory import LLMProviderFactory

logger = logging.getLogger(__name__)


LOCAL_EMBEDDING_PROVIDER = "openai-compatible"


@dataclass(frozen=True)
class LocalEmbeddingProfile:
    """Explicit deployment profile for a local OpenAI-compatible embedding endpoint."""

    base_url: str = field(repr=False)
    model: str
    dimension: int

    @property
    def fingerprint(self) -> str:
        """Hash non-secret profile identity; never persist endpoint plaintext or credentials."""
        identity = json.dumps(
            [LOCAL_EMBEDDING_PROVIDER, self.base_url, self.model, self.dimension], separators=(",", ":")
        )
        return hashlib.sha256(identity.encode()).hexdigest()


def get_local_embedding_profile(settings: Settings) -> LocalEmbeddingProfile | None:
    """Resolve the explicit local embedding profile, preserving legacy providers otherwise."""
    if getattr(settings, "embedding_provider", None) != LOCAL_EMBEDDING_PROVIDER:
        return None
    if settings.vector_db != "milvus":
        raise ValueError("OpenAI-compatible embeddings currently require Milvus profile enforcement")
    base_url = settings.embedding_base_url
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("EMBEDDING_BASE_URL must be configured for OpenAI-compatible embeddings")
    try:
        parsed = urlsplit(base_url.strip())
        # Access port to reject malformed/out-of-range port numbers.
        _ = parsed.port
        valid = (
            parsed.scheme in ("http", "https")
            and parsed.hostname
            and parsed.username is None
            and parsed.password is None
            and not parsed.query
            and not parsed.fragment
            and not any(char.isspace() for char in base_url)
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("EMBEDDING_BASE_URL must be an HTTP(S) URL without credentials, query or fragment")
    if not settings.embedding_model.strip():
        raise ValueError("EMBEDDING_MODEL must identify the configured embedding model")
    if not 1 <= settings.embedding_dim <= 4096:
        raise ValueError("EMBEDDING_DIM must be between 1 and 4096")
    return LocalEmbeddingProfile(base_url.rstrip("/"), settings.embedding_model, settings.embedding_dim)


def validate_local_vector(vector: list[float], dimension: int) -> None:
    """Reject malformed vectors before they can reach the index."""
    if len(vector) != dimension:
        raise ValueError(f"Embedding dimension mismatch: expected {dimension}, got {len(vector)}")
    if not all(
        isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value) for value in vector
    ):
        raise ValueError("Embedding contains invalid or non-finite values")
    if not any(vector):
        raise ValueError("Embedding must not be a zero vector")


@contextmanager
def _private_local_transport_logs() -> Iterator[None]:
    """Keep endpoint URLs and request details out of SDK transport logs for this call only."""
    request_thread = get_ident()

    class RequestThreadFilter(logging.Filter):
        def filter(self, record: logging.LogRecord) -> bool:
            return record.thread != request_thread

    filter_ = RequestThreadFilter()
    loggers = [logging.getLogger(name) for name in ("httpx", "httpcore.connection", "openai._base_client")]
    for transport_logger in loggers:
        transport_logger.addFilter(filter_)
    try:
        yield
    finally:
        for transport_logger in loggers:
            transport_logger.removeFilter(filter_)


def _get_local_embeddings(
    text: str | list[str], settings: Settings, profile: LocalEmbeddingProfile
) -> list[list[float]]:
    inputs = [text] if isinstance(text, str) else text
    if not inputs:
        return []
    # The SDK requires a token even for an unauthenticated local endpoint. This is
    # an intentionally non-secret placeholder; a configured key takes precedence.
    api_key = settings.embedding_api_key.get_secret_value() if settings.embedding_api_key else "local-embedding"
    try:
        # Explicit local endpoint: never send document text through an ambient
        # HTTP proxy or follow a redirect to another host.
        with (
            _private_local_transport_logs(),
            httpx.Client(trust_env=False, follow_redirects=False, timeout=60.0) as transport,
            OpenAI(
                base_url=profile.base_url, api_key=api_key, timeout=60.0, max_retries=0, http_client=transport
            ) as client,
        ):
            response = client.embeddings.create(model=profile.model, input=inputs)
    except (OpenAIError, ValueError) as exc:
        # Do not expose a server response body, endpoint or credentials in application logs.
        raise LLMProviderError(
            provider=LOCAL_EMBEDDING_PROVIDER,
            error_type="embedding_request_failed",
            message=f"Configured embedding endpoint request failed ({type(exc).__name__})",
        ) from None
    if response.model != profile.model:
        raise ValueError("Embedding response model does not match EMBEDDING_MODEL")
    if len(response.data) != len(inputs):
        raise ValueError(f"Embedding count mismatch: expected {len(inputs)}, got {len(response.data)}")

    # The protocol supplies an index per input; honor order and reject duplicate,
    # missing or out-of-range indexes rather than attaching vectors to wrong chunks.
    by_index = {}
    for item in response.data:
        if type(item.index) is not int or not 0 <= item.index < len(inputs) or item.index in by_index:
            raise ValueError("Embedding response contains invalid or duplicate input indexes")
        validate_local_vector(item.embedding, profile.dimension)
        by_index[item.index] = item.embedding
    logger.info(
        "Local embedding request completed: %d vectors, dimension %d, profile %s",
        len(inputs),
        profile.dimension,
        profile.fingerprint[:12],
    )
    return [by_index[i] for i in range(len(inputs))]


def get_embeddings_for_vector_store(
    text: str | list[str], settings: Settings, provider_name: str | None = None
) -> list[list[float]]:
    """
    Get embeddings using the provider-based approach with rate limiting.

    This is a utility function for vector stores to access embedding functionality
    without requiring complex dependency injection.

    Args:
        text: Single text string or list of text strings to embed
        settings: Settings object containing configuration
        provider_name: Legacy optional override. An explicit EMBEDDING_PROVIDER must match.

    Returns:
        List of embedding vectors

    Raises:
        LLMProviderError: If provider-related errors occur
        SQLAlchemyError: If database-related errors occur
        Exception: If other unexpected errors occur
    """
    configured = getattr(settings, "embedding_provider", None)
    configured = configured if isinstance(configured, str) else None
    if configured is not None and provider_name is not None and provider_name != configured:
        raise ValueError("Embedding provider override conflicts with EMBEDDING_PROVIDER")
    profile = get_local_embedding_profile(settings)
    if profile is not None:
        return _get_local_embeddings(text, settings, profile)

    # Existing database-backed providers are unchanged unless explicitly selected.
    # llm_provider_name is retained as the historical helper fallback.
    # Create session and get embeddings in one clean flow
    session_factory = create_session_factory()
    db = None  # Initialize to None to prevent NameError in finally block

    try:
        db = session_factory()
        factory = LLMProviderFactory(db, settings)
        # Use provided provider name, fall back to settings, default to watsonx
        provider = factory.get_provider(
            provider_name or configured or getattr(settings, "llm_provider_name", "watsonx")
        )
        return provider.get_embeddings(text)
    except LLMProviderError as e:
        logger.error("LLM provider error during embedding generation: %s", e)
        raise
    except SQLAlchemyError as e:
        logger.error("Database error during embedding generation: %s", e)
        raise
    except Exception as e:
        logger.error("Unexpected error during embedding generation: %s", e)
        raise
    finally:
        if db is not None:
            db.close()
