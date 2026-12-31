"""Regression tests for SM-01/02/03/05/08 (owning slices 2e/2f/3a/3b/3c/4b)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.config import Settings
from rag_solution.core.dependencies import AuthenticatedUser, require_collection_access_for_search
from rag_solution.file_management.database import Base
from rag_solution.generation.reasoning_adapter import ProviderCompletion, ReasoningAdapter
from rag_solution.models.conversation import ConversationMessage, ConversationSession
from rag_solution.repository.conversation_repository import ConversationRepository
from rag_solution.schemas.collection_schema import CollectionStatus
from rag_solution.schemas.conversation_schema import ConversationMessageInput, MessageRole, MessageType
from rag_solution.schemas.search_schema import SearchInput
from rag_solution.search.conversation_history import QAPair
from rag_solution.search.model_profile import GenerationMode, local_fixture_profile
from rag_solution.search.no_evidence import NO_EVIDENCE_ANSWER
from rag_solution.search.pipeline import PipelineRequest, SearchPipeline
from rag_solution.search.pipeline_config import RagPipelineConfig
from rag_solution.search.response_schema import SearchResponse
from rag_solution.services.pipeline.pipeline_executor import PipelineExecutor
from rag_solution.services.pipeline.search_context import SearchContext
from rag_solution.services.pipeline.base_stage import BaseStage, StageResult
from rag_solution.services.pipeline.stages.follow_up_rewrite_stage import FollowUpRewriteStage
from rag_solution.services.pipeline.stages.generation_stage import GenerationStage
from vectordbs.data_types import DocumentChunk, DocumentChunkMetadata, QueryResult, Source

pytestmark = pytest.mark.unit


def test_sm05_search_dependency_rejects_unready_collections() -> None:
    user_id, coll_id = uuid4(), uuid4()
    for bad_status in (CollectionStatus.CREATED, CollectionStatus.PROCESSING, CollectionStatus.ERROR):
        coll_svc = MagicMock()
        coll_svc.get_collection.return_value = SimpleNamespace(id=coll_id, status=bad_status)
        coll_svc.user_can_query.return_value = True
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(
                require_collection_access_for_search(
                    search_input=SearchInput(question="test", collection_id=coll_id, user_id=user_id),
                    user=AuthenticatedUser(user_id=user_id),
                    collection_service=coll_svc,
                )
            )
        assert exc_info.value.status_code == 400


