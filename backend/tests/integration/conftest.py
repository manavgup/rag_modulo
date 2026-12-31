"""Integration test fixtures - Real services via testcontainers."""

import os
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

# Add parent directories to path for imports
sys.path.append(str(Path(__file__).parent.parent.parent))

# Import atomic fixtures
sys.path.append(str(Path(__file__).parent.parent / "atomic"))


@pytest.fixture(scope="session")
def test_database_url():
    """Provide test database URL for integration tests."""
    return "postgresql+psycopg2://test:test@localhost:5432/test_db"


@pytest.fixture(scope="session")
def test_milvus_config():
    """Provide test Milvus configuration for integration tests."""
    return {"host": "localhost", "port": 19530, "collection_name": "test_collection"}


@pytest.fixture(scope="session")
def test_minio_config():
    """Provide test MinIO configuration for integration tests."""
    return {"endpoint": "localhost:9000", "access_key": "test", "secret_key": "test123", "bucket": "test-bucket"}


@pytest.fixture
def integration_settings():
    """Create settings for integration tests with real service configs."""
    settings = Mock()
    settings.jwt_secret_key = "test-secret-key"
    settings.rag_llm = "watsonx"
    settings.wx_api_key = os.getenv("WX_API_KEY", "test-api-key")
    settings.wx_project_id = os.getenv("WX_PROJECT_ID", "test-project-id")
    settings.wx_url = os.getenv("WX_URL", "https://test.watsonx.ai")
    settings.vector_db = "milvus"
    settings.milvus_host = "localhost"
    settings.milvus_port = 19530
    settings.postgres_url = "postgresql+psycopg2://test:test@localhost:5432/test_db"
    settings.minio_endpoint = "localhost:9000"
    settings.minio_access_key = "test"
    settings.minio_secret_key = "test123"
    return settings


@pytest.fixture
def mock_watsonx_provider():
    """Create a mock WatsonX provider for integration tests."""
    provider = Mock()
    provider.generate_response.return_value = "Test response from WatsonX"
    provider.embed_text.return_value = [0.1, 0.2, 0.3, 0.4, 0.5] * 100  # 500-dim vector
    provider.is_available.return_value = True
    return provider


@pytest.fixture
def db_session():
    """Real sync database session for integration tests."""
    import os

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Use test database from environment or docker-compose.test.yml settings
    database_url = os.getenv(
        "DATABASE_URL",
        f"postgresql+psycopg2://{os.getenv('COLLECTIONDB_USER', 'test_user')}:"
        f"{os.getenv('COLLECTIONDB_PASSWORD', 'test_pass')}@"
        f"{os.getenv('COLLECTIONDB_HOST', 'localhost')}:"
        f"{os.getenv('COLLECTIONDB_PORT', '5432')}/"
        f"{os.getenv('COLLECTIONDB_NAME', 'test_rag_modulo')}",
    )

    # Create sync engine
    engine = create_engine(database_url, echo=False)

    # Create session factory
    session_local = sessionmaker(bind=engine, expire_on_commit=False)

    # Create session
    session = session_local()

    try:
        yield session
        session.rollback()  # Rollback any uncommitted changes
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def mock_llm_provider_service():
    """Mock LLM provider service that returns iterable objects."""
    service = Mock()

    # Mock provider object with required attributes
    mock_provider = Mock()
    mock_provider.id = "test-id"
    mock_provider.name = "watsonx"
    mock_provider.base_url = "https://test.watsonx.ai"
    mock_provider.is_active = True
    mock_provider.is_default = True

    # Make get_all_providers return a list instead of Mock
    service.get_all_providers.return_value = [mock_provider]
    service.create_provider.return_value = mock_provider
    service.get_by_name.return_value = mock_provider

    return service


@pytest.fixture
def mock_llm_model_service():
    """Mock LLM model service for integration tests."""
    service = Mock()
    service.get_models_by_provider.return_value = []
    service.create_model.return_value = Mock()

    return service
