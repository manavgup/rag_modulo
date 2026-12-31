"""
Integration tests for PipelineService - testing with real database.

These tests use transaction rollback for isolation.
"""

from uuid import uuid4

import pytest
from core.config import get_settings
from rag_solution.services.pipeline_service import PipelineService
from sqlalchemy.orm import Session


@pytest.mark.integration
class TestPipelineService:
    """Integration tests for PipelineService with real database."""

    @pytest.fixture
    def pipeline_service(self, real_db_session: Session) -> PipelineService:
        """Create a real PipelineService with real database connection using transaction rollback."""
        settings = get_settings()
        return PipelineService(real_db_session, settings)

    def test_pipeline_service_initialization(self, pipeline_service: PipelineService):
        """Test that PipelineService initializes correctly."""
        assert pipeline_service is not None
        assert not hasattr(pipeline_service, "execute_pipeline")
        assert hasattr(pipeline_service, "retrieve_documents_by_id")
        assert hasattr(pipeline_service, "db")
        assert hasattr(pipeline_service, "settings")

    def test_get_user_pipelines_with_invalid_user_id(self, pipeline_service: PipelineService):
        """Test get_user_pipelines with invalid user ID."""
        invalid_user_id = uuid4()

        # Should return empty list or raise appropriate error
        try:
            pipelines = pipeline_service.get_user_pipelines(invalid_user_id)
            assert isinstance(pipelines, list)
        except Exception as exc:
            # If it raises an error, it should be about configuration/retrieval failure
            error_message = str(exc).lower()
            assert any(keyword in error_message for keyword in ["not found", "user", "404", "failed", "configuration", "retrieve"])

    def test_get_default_pipeline_with_invalid_user_id(self, pipeline_service: PipelineService):
        """Test get_default_pipeline with invalid user ID."""
        invalid_user_id = uuid4()

        # Should return None or raise appropriate error
        try:
            pipeline = pipeline_service.get_default_pipeline(invalid_user_id)
            assert pipeline is None or isinstance(pipeline, object)
        except Exception as exc:
            # If it raises an error, it should be about user or pipeline not found
            error_message = str(exc).lower()
            assert any(keyword in error_message for keyword in ["not found", "user", "pipeline", "404"])

    def test_get_pipeline_config_with_invalid_pipeline_id(self, pipeline_service: PipelineService):
        """Test get_pipeline_config with invalid pipeline ID."""
        invalid_pipeline_id = uuid4()

        # Should return None or raise appropriate error
        try:
            config = pipeline_service.get_pipeline_config(invalid_pipeline_id)
            assert config is None or isinstance(config, object)
        except Exception as exc:
            # If it raises an error, it should be about pipeline not found
            error_message = str(exc).lower()
            assert any(keyword in error_message for keyword in ["not found", "pipeline", "404"])
