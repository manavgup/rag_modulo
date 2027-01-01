"""Seed only the isolated smoke DB with a non-network model-provider fixture."""

import importlib
import os

from pydantic import SecretStr

from core.config import get_settings
from core.mock_auth import ensure_mock_user_exists
from rag_solution.file_management.database import SessionLocal
from rag_solution.schemas.llm_provider_schema import LLMProviderInput
from rag_solution.services.llm_provider_service import LLMProviderService
from rag_solution.services.user_service import UserService


def main() -> None:
    """Never call a provider; seed the actual datastore required for mock-user defaults."""
    if os.environ.get("RAG_SMOKE_FIXTURE") != "1" or os.environ.get("SKIP_AUTH") != "true":
        raise RuntimeError("Smoke fixtures require the explicit isolated runner")
    settings = get_settings()
    if settings.collectiondb_host != "postgres-e2e" or settings.collectiondb_name != "e2e_rag_db":
        raise RuntimeError("Refusing to seed a non-isolated database")
    if settings.wx_api_key or settings.openai_api_key or settings.anthropic_api_key:
        raise RuntimeError("Refusing smoke fixture with configured provider credentials")
    # Import the actual application to register all SQLAlchemy models.
    importlib.import_module("main")
    with SessionLocal() as db:
        service = LLMProviderService(db)
        if service.get_all_providers():
            raise RuntimeError("Expected an isolated database without provider rows")
        service.create_provider(
            LLMProviderInput(
                name="openai",
                base_url="http://127.0.0.1:9/v1",
                api_key=SecretStr("smoke-fixture-not-a-real-key"),
                is_default=True,
            )
        )
        user_id = ensure_mock_user_exists(db, settings)
        user = UserService(db, settings).get_user_by_id(user_id)
        if user.email != settings.mock_user_email:
            raise RuntimeError("Mock user did not persist")
    print("Smoke provider fixture and mock-user defaults persisted; no external API invoked")


if __name__ == "__main__":
    main()
