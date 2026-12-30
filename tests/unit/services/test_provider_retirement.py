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
@pytest.mark.parametrize(
    "setting", ["LLM_PROVIDER", "EMBEDDING_PROVIDER", "PODCAST_AUDIO_PROVIDER", "PODCAST_FALLBACK_AUDIO_PROVIDER"]
)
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


@pytest.fixture
def upgrade_db(tmp_path, monkeypatch):
    """Real SQLAlchemy transactions/FK checks; adapt only PostgreSQL JSONB typing."""
    from sqlalchemy import JSON, create_engine, event
    from sqlalchemy.orm import Session

    from rag_solution.file_management.database import Base
    from rag_solution.models.collection import Collection
    from rag_solution.models.llm_model import LLMModel
    from rag_solution.models.llm_parameters import LLMParameters
    from rag_solution.models.llm_provider import LLMProvider
    from rag_solution.models.pipeline import PipelineConfig
    from rag_solution.models.prompt_template import PromptTemplate
    from rag_solution.models.team import Team
    from rag_solution.models.user import User
    from rag_solution.models.user_team import UserTeam

    monkeypatch.setattr(PipelineConfig.__table__.c.config_metadata, "type", JSON())
    engine = create_engine(f"sqlite:///{tmp_path / 'upgrade.sqlite'}")

    @event.listens_for(engine, "connect")
    def enforce_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    tables = [
        model.__table__
        for model in (
            LLMProvider,
            LLMModel,
            User,
            Team,
            UserTeam,
            Collection,
            PipelineConfig,
            PromptTemplate,
            LLMParameters,
        )
    ]
    Base.metadata.create_all(engine, tables=tables)
    try:
        with Session(engine, autoflush=False) as db:
            yield db
    finally:
        engine.dispose()


@pytest.fixture
def local_generation_settings(tmp_path):
    return Settings(
        _env_file=None,
        FILE_STORAGE_PATH=str(tmp_path),
        LLM_PROVIDER="openai",
        OPENAI_BASE_URL="http://generation-server:8081/v1",
        OPENAI_API_KEY=None,
        ANTHROPIC_API_KEY=None,
        RAG_LLM="Qwen/Qwen3-1.7B",
        EMBEDDING_PROVIDER="openai-compatible",
        EMBEDDING_BASE_URL="http://embedding-server:8080/v1",
        EMBEDDING_MODEL="Qwen/Qwen3-Embedding-0.6B",
        EMBEDDING_DIM=1024,
    )


@pytest.mark.unit
@pytest.mark.parametrize("existing_supported", [False, True])
def test_existing_database_upgrade_uses_one_explicit_default_preserves_history(
    upgrade_db, local_generation_settings, existing_supported
):
    from rag_solution.models.llm_model import LLMModel
    from rag_solution.models.llm_provider import LLMProvider
    from rag_solution.models.pipeline import PipelineConfig
    from rag_solution.models.prompt_template import PromptTemplate
    from rag_solution.models.user import User
    from rag_solution.repository.user_provider_repository import UserProviderRepository
    from rag_solution.schemas.llm_model_schema import ModelType
    from rag_solution.schemas.llm_provider_schema import RetiredProviderError
    from rag_solution.schemas.pipeline_schema import PipelineConfigInput
    from rag_solution.schemas.user_schema import UserInput
    from rag_solution.services.pipeline_service import PipelineService
    from rag_solution.services.system_initialization_service import SystemInitializationService
    from rag_solution.services.user_service import UserService

    db = upgrade_db
    old_provider = LLMProvider(
        name="Watson-X", base_url="https://retired.invalid", api_key="historical", is_active=True, is_default=True
    )
    db.add(old_provider)
    db.flush()
    old_model = LLMModel(
        provider_id=old_provider.id,
        model_id="historical-model",
        default_model_id="historical-model",
        model_type=ModelType.GENERATION,
        is_default=True,
        is_active=True,
    )
    legacy_user = User(
        ibm_id="legacy-user", email="legacy@example.com", name="Legacy", preferred_provider_id=old_provider.id
    )
    db.add_all([legacy_user, old_model])
    db.flush()
    old_pipeline = PipelineConfig(
        user_id=legacy_user.id,
        provider_id=old_provider.id,
        name="Legacy Pipeline",
        embedding_model="old-model",
        is_default=True,
    )
    db.add(old_pipeline)
    if existing_supported:
        existing_provider = LLMProvider(
            name="openai", base_url="https://api.openai.com", api_key="unused", is_active=True, is_default=False
        )
        db.add(existing_provider)
        db.flush()
        old_openai_model = LLMModel(
            provider_id=existing_provider.id,
            model_id="gpt-3.5-turbo",
            default_model_id="gpt-3.5-turbo",
            model_type=ModelType.GENERATION,
            is_default=True,
            is_active=True,
        )
        configured_model = LLMModel(
            provider_id=existing_provider.id,
            model_id="Qwen/Qwen3-1.7B",
            default_model_id="old-model-id",
            model_type=ModelType.GENERATION,
            is_default=False,
            is_active=False,
        )
        db.add_all([old_openai_model, configured_model])
        db.flush()
        old_openai_model_id, configured_model_id = old_openai_model.id, configured_model.id
    db.commit()
    old_ids = old_provider.id, old_model.id, legacy_user.id, old_pipeline.id
    service = SystemInitializationService(db, local_generation_settings)

    # Explicit supported endpoint startup and repeated startup are idempotent.
    for _ in range(2):
        result = service.initialize_providers(raise_on_error=True)
        assert len(result) == 1
        assert result[0].name == "openai"
        assert db.query(LLMProvider).filter_by(is_active=True, is_default=True).count() == 1
        assert LLMProviderService(db).get_default_provider().id == result[0].id
        models = db.query(LLMModel).filter_by(provider_id=result[0].id, is_default=True).all()
        assert [m.model_id for m in models] == ["Qwen/Qwen3-1.7B"]
        assert models[0].is_active
        assert models[0].default_model_id == "Qwen/Qwen3-1.7B"
        if existing_supported:
            assert models[0].id == configured_model_id
            assert db.get(LLMModel, old_openai_model_id).model_id == "gpt-3.5-turbo"
            assert not db.get(LLMModel, old_openai_model_id).is_default

    supported_id = result[0].id
    old_provider_id, old_model_id, legacy_user_id, old_pipeline_id = old_ids
    db.expire_all()
    assert db.get(LLMProvider, old_provider_id).name == "Watson-X"
    assert not db.get(LLMProvider, old_provider_id).is_default
    assert db.get(LLMModel, old_model_id).provider_id == old_provider_id
    assert db.get(User, legacy_user_id).preferred_provider_id == old_provider_id
    assert db.get(PipelineConfig, old_pipeline_id).provider_id == old_provider_id

    # Legacy selections stay fail-closed. Missing template recovery must not
    # prevent an existing user from authenticating to make an explicit change.
    with pytest.raises(LLMProviderError, match="retired"):
        LLMProviderService(db).get_user_provider(legacy_user_id)
    with pytest.raises(RetiredProviderError, match="retired"):
        UserProviderRepository(db).get_user_provider(legacy_user_id)
    user_service = UserService(db, local_generation_settings)
    user_input = UserInput(ibm_id="legacy-user", email="legacy@example.com", name="Legacy")
    assert user_service.get_or_create_user(user_input).id == legacy_user_id
    assert user_service.get_or_create_by_email(user_input.email).id == legacy_user_id
    assert db.query(PromptTemplate).filter_by(user_id=legacy_user_id).count() == 0
    assert db.get(User, legacy_user_id).preferred_provider_id == old_provider_id

    # Exercise real metadata services with only the external vector server
    # isolated. Do not represent a mocked vector store as a RAG inference test.
    with patch("rag_solution.services.pipeline_service.VectorStoreFactory"):
        pipeline_service = PipelineService(db, local_generation_settings)
        user_service.set_user_preferred_provider(legacy_user_id, supported_id)
        assert LLMProviderService(db).get_user_provider(legacy_user_id).id == supported_id
        pipeline_service.update_pipeline(
            old_pipeline_id,
            PipelineConfigInput(
                name="Legacy Pipeline",
                user_id=legacy_user_id,
                provider_id=supported_id,
                embedding_model=local_generation_settings.embedding_model,
                is_default=True,
            ),
        )
        assert db.get(PipelineConfig, old_pipeline_id).provider_id == supported_id

        # Brand new user bootstrap exercises real provider, template,
        # parameter and pipeline database writes with the configured default.
        new_user = user_service.create_user(UserInput(ibm_id="new-user", email="new@example.com", name="New User"))
        assert LLMProviderService(db).get_user_provider(new_user.id).id == supported_id
        assert db.query(PromptTemplate).filter_by(user_id=new_user.id).count() >= 3
        assert pipeline_service.get_default_pipeline(new_user.id).provider_id == supported_id


@pytest.mark.unit
def test_no_explicit_supported_default_leaves_retired_database_fail_closed(upgrade_db, tmp_path):
    from rag_solution.models.llm_provider import LLMProvider
    from rag_solution.services.system_initialization_service import SystemInitializationService

    db = upgrade_db
    retired = LLMProvider(
        name="watsonx", base_url="https://retired.invalid", api_key="historical", is_active=True, is_default=True
    )
    db.add(retired)
    db.commit()
    settings = Settings(
        _env_file=None,
        FILE_STORAGE_PATH=str(tmp_path),
        OPENAI_BASE_URL=None,
        OPENAI_API_KEY=None,
        ANTHROPIC_API_KEY=None,
        LLM_PROVIDER="openai",
    )
    assert not SystemInitializationService(db, settings).initialize_providers(raise_on_error=True)
    assert db.get(LLMProvider, retired.id).is_default
    with pytest.raises(LLMProviderError, match="retired"):
        LLMProviderService(db).get_default_provider()


@pytest.mark.unit
def test_fresh_database_provider_bootstrap_is_idempotent(upgrade_db, local_generation_settings):
    from rag_solution.models.llm_model import LLMModel
    from rag_solution.models.llm_provider import LLMProvider
    from rag_solution.services.system_initialization_service import SystemInitializationService

    service = SystemInitializationService(upgrade_db, local_generation_settings)
    provider_ids = [service.initialize_providers(raise_on_error=True)[0].id for _ in range(2)]
    assert provider_ids[0] == provider_ids[1]
    assert upgrade_db.query(LLMProvider).count() == 1
    assert upgrade_db.query(LLMModel).count() == 1
    assert LLMProviderService(upgrade_db).get_default_provider().id == provider_ids[0]


@pytest.mark.unit
def test_explicit_default_does_not_silently_reactivate_admin_disabled_provider(upgrade_db, local_generation_settings):
    from rag_solution.models.llm_model import LLMModel
    from rag_solution.models.llm_provider import LLMProvider
    from rag_solution.models.pipeline import PipelineConfig
    from rag_solution.models.user import User
    from rag_solution.schemas.llm_model_schema import ModelType
    from rag_solution.services.system_initialization_service import SystemInitializationService

    db = upgrade_db
    old = LLMProvider(
        name="watsonx", base_url="https://retired.invalid", api_key="historical", is_active=True, is_default=True
    )
    disabled = LLMProvider(
        name="openai",
        base_url="https://disabled.invalid",
        api_key="historical-disabled",
        is_active=False,
        is_default=False,
    )
    db.add_all([old, disabled])
    db.flush()
    disabled_model = LLMModel(
        provider_id=disabled.id,
        model_id="old-model",
        default_model_id="old-model",
        model_type=ModelType.GENERATION,
        is_active=False,
        is_default=True,
    )
    user = User(ibm_id="legacy-user", email="legacy@example.com", name="Legacy", preferred_provider_id=old.id)
    db.add_all([disabled_model, user])
    db.flush()
    pipeline = PipelineConfig(
        user_id=user.id, provider_id=old.id, name="Legacy", embedding_model="historical-model", is_default=True
    )
    db.add(pipeline)
    db.commit()
    ids = old.id, disabled.id, disabled_model.id, user.id, pipeline.id

    service = SystemInitializationService(db, local_generation_settings)
    with pytest.raises(LLMProviderError, match="default provider is disabled"):
        service.initialize_providers(raise_on_error=True)
    assert not service.initialize_providers(raise_on_error=False)

    db.expire_all()
    old_id, disabled_id, model_id, user_id, pipeline_id = ids
    assert db.get(LLMProvider, old_id).is_default
    persisted = db.get(LLMProvider, disabled_id)
    assert not persisted.is_active and not persisted.is_default
    assert persisted.base_url == "https://disabled.invalid"
    assert persisted.api_key == "historical-disabled"
    assert db.get(LLMModel, model_id).model_id == "old-model"
    assert not db.get(LLMModel, model_id).is_active
    assert db.query(LLMModel).count() == 1
    assert db.get(User, user_id).preferred_provider_id == old_id
    assert db.get(PipelineConfig, pipeline_id).provider_id == old_id

    # The administrator can explicitly activate the chosen provider. Only then
    # does startup transfer the system default and configure the local model.
    LLMProviderService(db).update_provider(disabled_id, LLMProviderUpdate(is_active=True))
    result = service.initialize_providers(raise_on_error=True)
    assert result[0].id == disabled_id and result[0].is_active and result[0].is_default
    assert db.query(LLMProvider).filter_by(is_active=True, is_default=True).count() == 1
    assert not db.get(LLMProvider, old_id).is_default
    assert db.get(User, user_id).preferred_provider_id == old_id
    assert db.get(PipelineConfig, pipeline_id).provider_id == old_id
