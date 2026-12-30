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


def _make_sqlite_session():
    engine = create_engine("sqlite:///:memory:")
    from rag_solution.models.collection import Collection
    from rag_solution.models.user import User

    Base.metadata.create_all(
        engine,
        tables=[User.__table__, Collection.__table__, ConversationSession.__table__, ConversationMessage.__table__],
    )
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)()


def test_sm08_same_timestamp_tie_keeps_complete_turn() -> None:
    db = _make_sqlite_session()
    user_id, coll_id = uuid4(), uuid4()
    sess = ConversationSession(
        user_id=user_id, collection_id=coll_id, session_name="SM-08", status="active", is_archived=False
    )
    db.add(sess)
    db.commit()
    same_ts = datetime(2026, 12, 30, 8, 0, 0, tzinfo=UTC)
    user_msg_id, asst_msg_id = uuid4(), uuid4()
    # Adversarial UUID order: assistant id sorts before user — pairing must use role, not id.
    if str(asst_msg_id) > str(user_msg_id):
        user_msg_id, asst_msg_id = asst_msg_id, user_msg_id
    db.add(
        ConversationMessage(
            id=user_msg_id,
            session_id=sess.id,
            content="What was IBM 2025 revenue?",
            role="user",
            message_type="question",
            created_at=same_ts,
        )
    )
    db.add(
        ConversationMessage(
            id=asst_msg_id,
            session_id=sess.id,
            content="IBM 2025 revenue was $67,535M.",
            role="assistant",
            message_type="answer",
            created_at=same_ts,
        )
    )
    db.commit()
    pairs = ConversationRepository(db).complete_qa_pairs_newest_first(sess.id)
    assert len(pairs) == 1
    assert pairs[0].user == "What was IBM 2025 revenue?"
    assert pairs[0].assistant == "IBM 2025 revenue was $67,535M."
    db.close()


def test_sm08b_empty_user_content_still_pairs() -> None:
    db = _make_sqlite_session()
    user_id, coll_id = uuid4(), uuid4()
    sess = ConversationSession(
        user_id=user_id, collection_id=coll_id, session_name="SM-08b", status="active", is_archived=False
    )
    db.add(sess)
    db.commit()
    db.add(
        ConversationMessage(
            session_id=sess.id,
            content="",
            role="user",
            message_type="question",
            created_at=datetime(2026, 12, 30, 8, 0, 1, tzinfo=UTC),
        )
    )
    db.add(
        ConversationMessage(
            session_id=sess.id,
            content="Please clarify your question.",
            role="assistant",
            message_type="answer",
            created_at=datetime(2026, 12, 30, 8, 0, 2, tzinfo=UTC),
        )
    )
    db.commit()
    pairs = ConversationRepository(db).complete_qa_pairs_newest_first(sess.id)
    assert len(pairs) == 1
    assert pairs[0].user == ""
    assert pairs[0].assistant == "Please clarify your question."
    db.close()
