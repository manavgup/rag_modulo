"""Shared embedding utilities for vector stores.

This module provides common embedding functionality used across all vector store implementations,
eliminating code duplication and ensuring consistent behavior.
"""

import hashlib
import json
import logging
import math
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from threading import get_ident
from urllib.parse import urlsplit

import httpx
from openai import OpenAI, OpenAIError
from openai.types import CreateEmbeddingResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from core.config import Settings
from core.custom_exceptions import LLMProviderError
from rag_solution.file_management.database import SessionLocal
from rag_solution.generation.providers.factory import LLMProviderFactory

_request_db: ContextVar[Session | None] = ContextVar("request_db", default=None)
_request_factory: ContextVar[LLMProviderFactory | None] = ContextVar("request_factory", default=None)


def bind_request_embeddings(
    db: Session, factory: LLMProviderFactory
) -> tuple[Token[Session | None], Token[LLMProviderFactory | None]]:
    """Bind the request session and provider factory for embedding lookups."""
    return _request_db.set(db), _request_factory.set(factory)


def reset_request_embeddings(
    tokens: tuple[Token[Session | None], Token[LLMProviderFactory | None]],
) -> None:
    db_token, factory_token = tokens
    _request_db.reset(db_token)
    _request_factory.reset(factory_token)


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


def _plan_local_batches(inputs: list[str], model: str, batch_size: int, max_bytes: int) -> list[list[str]]:
    """Plan every request before any network I/O, without changing input text."""
    if batch_size <= 0 or max_bytes <= 0:
        raise ValueError("Local embedding batch size and request byte limit must be positive")

    # The OpenAI SDK adds encoding_format=base64 when omitted. Standard JSON ASCII
    # escaping and spaces conservatively upper-bound its compact UTF-8 request.
    empty_body_bytes = len(json.dumps({"model": model, "input": [], "encoding_format": "base64"}).encode("ascii"))
    batches: list[list[str]] = []
    batch: list[str] = []
    current_bytes = empty_body_bytes
    for text in inputs:
        item_bytes = len(json.dumps(text).encode("ascii"))
        if empty_body_bytes + item_bytes > max_bytes:
            raise ValueError("A single embedding input exceeds the configured local request byte limit")
        separator_bytes = 2 if batch else 0
        if batch and (len(batch) >= batch_size or current_bytes + separator_bytes + item_bytes > max_bytes):
            batches.append(batch)
            batch = []
            current_bytes = empty_body_bytes
            separator_bytes = 0
        batch.append(text)
        current_bytes += separator_bytes + item_bytes
    if batch:
        batches.append(batch)
    return batches


def _validated_local_response(
    response: CreateEmbeddingResponse, expected_count: int, profile: LocalEmbeddingProfile
) -> list[list[float]]:
    if response.model != profile.model:
        raise ValueError("Embedding response model does not match EMBEDDING_MODEL")
    if len(response.data) != expected_count:
        raise ValueError(f"Embedding count mismatch: expected {expected_count}, got {len(response.data)}")

    # Indexes are relative to each request. Validate, then reconstruct input order.
    by_index: dict[int, list[float]] = {}
    for item in response.data:
        if type(item.index) is not int or not 0 <= item.index < expected_count or item.index in by_index:
            raise ValueError("Embedding response contains invalid or duplicate input indexes")
        validate_local_vector(item.embedding, profile.dimension)
        by_index[item.index] = item.embedding
    return [by_index[i] for i in range(expected_count)]


def _local_embedding_transport_error(exc: Exception) -> LLMProviderError:
    # Do not expose a server response body, endpoint or credentials.
    return LLMProviderError(
        provider=LOCAL_EMBEDDING_PROVIDER,
        error_type="embedding_request_failed",
        message=f"Configured embedding endpoint request failed ({type(exc).__name__})",
    )


def _get_local_embeddings(
    text: str | list[str], settings: Settings, profile: LocalEmbeddingProfile
) -> list[list[float]]:
    inputs = [text] if isinstance(text, str) else text
    if not inputs:
        return []
    batches = _plan_local_batches(
        inputs, profile.model, settings.embedding_batch_size, settings.embedding_local_max_request_bytes
    )
    api_key = settings.embedding_api_key.get_secret_value() if settings.embedding_api_key else "local-embedding"
    vectors: list[list[float]] = []
    with ExitStack() as stack:
        try:
            # Explicit local endpoint: no ambient HTTP proxy or redirect.
            stack.enter_context(_private_local_transport_logs())
            transport = stack.enter_context(httpx.Client(trust_env=False, follow_redirects=False, timeout=60.0))
            client = stack.enter_context(
                OpenAI(base_url=profile.base_url, api_key=api_key, timeout=60.0, max_retries=0, http_client=transport)
            )
        except (OpenAIError, ValueError) as exc:
            raise _local_embedding_transport_error(exc) from None
        for batch in batches:
            try:
                response = client.embeddings.create(model=profile.model, input=batch)
            except (OpenAIError, ValueError) as exc:
                raise _local_embedding_transport_error(exc) from None
            vectors.extend(_validated_local_response(response, len(batch), profile))

    # No partial result can escape: the caller assigns vectors only after this
    # complete, ordered list has been returned.
    if len(vectors) != len(inputs):
        raise ValueError("Embedding count mismatch across local batches")
    logger.info(
        "Local embedding request completed: %d vectors, %d batches, dimension %d, profile %s",
        len(vectors),
        len(batches),
        profile.dimension,
        profile.fingerprint[:12],
    )
    return vectors


def plan_embedding_request_stats(texts: list[str], settings: Settings) -> tuple[int, int]:
    """Return embedding HTTP request count and configured batch size for a chunk list."""
    if not texts:
        return 0, max(1, int(getattr(settings, "embedding_batch_size", 1) or 1))
    profile = get_local_embedding_profile(settings)
    batch_size = max(1, int(getattr(settings, "embedding_batch_size", 1) or 1))
    if profile is not None:
        batches = _plan_local_batches(texts, profile.model, batch_size, settings.embedding_local_max_request_bytes)
        return len(batches), batch_size
    return 1, len(texts)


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
    request_db = _request_db.get()
    owns_session = request_db is None
    db = SessionLocal() if owns_session else request_db

    try:
        factory = _request_factory.get() or LLMProviderFactory(db, settings)
        # Use provided provider name, fall back to settings, default to watsonx
        provider = factory.get_provider(provider_name or configured or settings.llm_provider)
        if not owns_session and db.in_transaction():
            db.rollback()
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
        if owns_session and db is not None:
            db.close()
