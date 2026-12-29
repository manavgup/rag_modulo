"""Retired provider cannot be configured or selected; local embedding defaults are explicit."""
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest

from core.config import Settings
from core.custom_exceptions import LLMProviderError
from rag_solution.generation.providers.factory import LLMProviderFactory
from rag_solution.schemas.llm_provider_schema import LLMProviderInput, LLMProviderUpdate
from rag_solution.services.llm_provider_service import LLMProviderService
from vectordbs.utils.embeddings import get_embeddings_for_vector_store


@pytest.mark.unit
@pytest.mark.parametrize("setting", ["LLM_PROVIDER", "EMBEDDING_PROVIDER", "PODCAST_AUDIO_PROVIDER", "PODCAST_FALLBACK_AUDIO_PROVIDER"])
def test_retired_provider_settings_rejected(setting: str, tmp_path) -> None:
    with pytest.raises(ValueError, match="retired"):
        Settings(_env_file=None, FILE_STORAGE_PATH=str(tmp_path), **{setting: "watsonx"})


@pytest.mark.unit
@pytest.mark.parametrize("name", ["watsonx", "WatsonX", "watson-x"])
def test_retired_provider_not_creatable_or_renamable(name: str) -> None:
    with pytest.raises(ValueError, match="retired"):
        LLMProviderInput(name=name, base_url="https://example.invalid")
    with pytest.raises(ValueError, match="retired"):
        LLMProviderUpdate(name=name)


@pytest.mark.unit
def test_factory_does_not_register_or_select_retired_provider() -> None:
    assert "watsonx" not in LLMProviderFactory.list_providers()
    factory = LLMProviderFactory(Mock(), Mock())
    with pytest.raises(LLMProviderError, match="retired"):
        factory.get_provider("WatsonX")


@pytest.mark.unit
def test_existing_preference_requires_explicit_reconfiguration() -> None:
    db = Mock()
    db.query.return_value.filter.return_value.first.return_value = Mock(preferred_provider_id=uuid4())
    service = LLMProviderService(db)
    service.repository = Mock()
    provider = Mock()
    provider.name = "watsonx"
    service.repository.get_provider_by_id.return_value = provider
    with pytest.raises(LLMProviderError, match="retired"):
        service.get_user_provider(uuid4())
    service.repository.get_default_provider.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.unit
def test_unconfigured_embedding_endpoint_cannot_fall_back_to_remote(tmp_path, monkeypatch) -> None:
    # This asserts model defaults, not the CI runner's explicitly overridden profile.
    for name in ("EMBEDDING_PROVIDER", "EMBEDDING_MODEL", "EMBEDDING_DIM", "VECTOR_DB"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None, FILE_STORAGE_PATH=str(tmp_path), EMBEDDING_BASE_URL=None)
    assert settings.embedding_provider == "openai-compatible"
    assert settings.embedding_model == "Qwen/Qwen3-Embedding-0.6B"
    assert settings.embedding_dim == 1024
    with patch("vectordbs.utils.embeddings.create_session_factory") as factory:
        with pytest.raises(ValueError, match="EMBEDDING_BASE_URL"):
            get_embeddings_for_vector_store("query", settings)
    factory.assert_not_called()


@pytest.mark.unit
def test_legacy_default_reports_retirement_without_provider_fallback() -> None:
    db = Mock()
    db.query.return_value.filter.return_value.first.return_value = Mock(preferred_provider_id=None)
    service = LLMProviderService(db)
    service.repository = Mock()
    provider = Mock()
    provider.name = "Watson-X"
    service.repository.get_default_provider.return_value = provider
    with pytest.raises(LLMProviderError, match="retired"):
        service.get_user_provider(uuid4())
    with pytest.raises(LLMProviderError, match="retired"):
        service.get_default_provider()
    service.repository.get_all_providers.assert_not_called()
    db.commit.assert_not_called()
