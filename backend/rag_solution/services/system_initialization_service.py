from pydantic import UUID4, SecretStr
from sqlalchemy.orm import Session

from core.config import Settings
from core.custom_exceptions import LLMProviderError
from core.logging_utils import get_logger
from rag_solution.schemas.llm_model_schema import LLMModelInput, LLMModelUpdate, ModelType
from rag_solution.schemas.llm_provider_schema import LLMProviderInput, LLMProviderOutput, LLMProviderUpdate
from rag_solution.services.llm_model_service import LLMModelService
from rag_solution.services.llm_provider_service import LLMProviderService

logger = get_logger("services.system_initialization")


class SystemInitializationService:
    def __init__(self, db: Session, settings: Settings) -> None:
        """Initialize service with dependency injection.

        Args:
            db: Database session
            settings: Configuration settings
        """
        self.db = db
        self.settings = settings
        self.llm_provider_service = LLMProviderService(db)
        self.llm_model_service = LLMModelService(db)

    def initialize_providers(self, raise_on_error: bool = False) -> list[LLMProviderOutput]:
        try:
            existing_providers = {p.name: p for p in self.llm_provider_service.get_all_providers()}
            logger.info(f"Found existing providers: {list(existing_providers.keys())}")
        except Exception as e:
            logger.error(f"Error getting existing providers: {e!s}")
            if raise_on_error:
                raise LLMProviderError("unknown", "initialization", str(e)) from e
            return []

        default_configs = self._get_provider_configs()
        if not default_configs:
            logger.warning("No provider configurations available")
            return []

        initialized_providers: list[LLMProviderOutput] = []

        for name, config in default_configs.items():
            try:
                provider = self._initialize_single_provider(name, config, existing_providers.get(name), raise_on_error)
                if provider:
                    initialized_providers.append(provider)
            except Exception as e:
                logger.error(f"Error initializing provider {name}: {e!s}")
                if raise_on_error:
                    raise LLMProviderError(name, "initialization", str(e)) from e

        logger.info(f"Completed provider initialization. Count: {len(initialized_providers)}")
        return initialized_providers

    def _get_provider_configs(self) -> dict[str, LLMProviderInput]:
        configs: dict[str, LLMProviderInput] = {}

        local_base_url = self._local_openai_base_url()
        if local_base_url:
            configs["openai"] = LLMProviderInput.model_validate(
                {
                    "name": "openai",
                    "base_url": local_base_url,
                    "api_key": SecretStr(self.settings.openai_api_key or "local-generation"),
                    "is_default": self.settings.llm_provider == "openai",
                }
            )
            logger.info("Added self-hosted OpenAI-compatible configuration")
        elif self.settings.openai_api_key:
            configs["openai"] = LLMProviderInput.model_validate(
                {
                    "name": "openai",
                    "base_url": "https://api.openai.com",
                    "api_key": SecretStr(self.settings.openai_api_key),
                    "is_default": self.settings.llm_provider == "openai",
                }
            )
            logger.info("Added OpenAI configuration")

        if self.settings.anthropic_api_key:
            configs["anthropic"] = LLMProviderInput.model_validate(
                {
                    "name": "anthropic",
                    "base_url": "https://api.anthropic.com",
                    "api_key": SecretStr(self.settings.anthropic_api_key),
                    "is_default": self.settings.llm_provider == "anthropic",
                }
            )
            logger.info("Added Anthropic configuration")

        return configs

    def _local_openai_base_url(self) -> str | None:
        base_url = getattr(self.settings, "openai_base_url", None)
        return base_url.strip() if isinstance(base_url, str) and base_url.strip() else None

    def _setup_local_generation_model(self, provider_id: UUID4) -> None:
        """Register RAG_LLM as the default generation model of a self-hosted endpoint."""
        model_input = LLMModelInput(
            provider_id=provider_id,
            model_id=self.settings.rag_llm,
            default_model_id=self.settings.rag_llm,
            model_type=ModelType.GENERATION,
            timeout=300,
            is_default=True,
            is_active=True,
        )
        existing = next(
            (
                m
                for m in self.llm_model_service.get_models_by_provider(provider_id)
                if m.model_type == ModelType.GENERATION and m.model_id == self.settings.rag_llm
            ),
            None,
        )
        if existing is None:
            self.llm_model_service.create_model(model_input)
        else:
            # Preserve historical model rows; reactivate/select only the model
            # explicitly configured for this local generation endpoint.
            self.llm_model_service.update_model(
                existing.id,
                LLMModelUpdate(default_model_id=self.settings.rag_llm, timeout=300, is_default=True, is_active=True),
            )

    def _initialize_single_provider(
        self,
        name: str,
        config: LLMProviderInput,
        existing_provider: LLMProviderOutput | None,
        raise_on_error: bool,
    ) -> LLMProviderOutput | None:
        try:
            if existing_provider:
                if config.is_default and not existing_provider.is_active:
                    # A configured default must actually be usable. Preserve an
                    # administrator's explicit disable decision and all historical
                    # configuration rather than silently claiming startup success.
                    raise LLMProviderError(
                        name,
                        "inactive_default_provider",
                        "Configured default provider is disabled; explicitly enable it or select another supported default before restarting",
                    )
                logger.info(f"Updating provider: {name}")
                provider = self.llm_provider_service.update_provider(
                    existing_provider.id, LLMProviderUpdate(**config.model_dump(exclude_unset=True))
                )
                if not provider:
                    raise LLMProviderError(name, "update", f"Failed to update {name}")
            else:
                logger.info(f"Creating provider: {name}")
                provider = self.llm_provider_service.create_provider(config)

            if name == "openai" and self._local_openai_base_url():
                self._setup_local_generation_model(provider.id)

            return provider
        except Exception as e:
            logger.error(f"Provider initialization error: {e!s}")
            if raise_on_error:
                raise
            return None

    def initialize_default_users(self, raise_on_error: bool = False) -> bool:
        """Initialize default users based on environment configuration.

        In development (SKIP_AUTH=true), creates the mock user for testing.
        This ensures users are automatically recreated after database wipes.

        Args:
            raise_on_error: Whether to raise exceptions on errors

        Returns:
            bool: True if user initialization succeeded or was skipped, False otherwise
        """
        try:
            # Only create mock user when authentication is bypassed
            if self.settings.skip_auth:
                from core.mock_auth import ensure_mock_user_exists

                logger.info("Initializing mock user for development (SKIP_AUTH=true)")
                user_id = ensure_mock_user_exists(self.db, self.settings)
                logger.info(f"Mock user initialized successfully: {user_id}")
                return True
            else:
                logger.info("Authentication enabled, skipping mock user initialization")
                return True

        except Exception as e:
            logger.error(f"Error initializing default users: {e!s}")
            if raise_on_error:
                raise
            return False
