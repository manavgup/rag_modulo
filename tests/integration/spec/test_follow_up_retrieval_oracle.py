"""Follow-up retrieval oracle (C02/C03) via SearchPipeline stages — slice 3e."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from rag_solution.models import Base, Collection, ConversationSession, ConversationSummary, User
from rag_solution.models.conversation import ConversationMessage
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.repository.conversation_repository import ConversationRepository
from rag_solution.schemas.collection_schema import CollectionStatus
from rag_solution.schemas.conversation_schema import ConversationMessageInput, MessageRole, MessageType
from rag_solution.search.model_profile import profile_for_runtime
from rag_solution.search.pipeline import PipelineRequest, SearchPipeline
from rag_solution.search.pipeline_config import RagPipelineConfig
from rag_solution.services.pipeline_service import PipelineService
from rag_solution.services.prompt_template_service import PromptTemplateService
from rag_solution.services.search_service import SearchService
from tests.unit.spec.behavioral_search import (
    FISCAL_2024,
    FISCAL_2025,
    QUESTION_2024,
    QUESTION_2025,
    QUESTION_COMPARE,
    result_for,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


def _is_rewrite_prompt(prompt: str) -> bool:
    return "Follow-up:" in prompt and "Rewritten search query:" in prompt


def _follow_up_from_rewrite_prompt(prompt: str) -> str:
    return prompt.rsplit("Follow-up:", 1)[-1].split("Rewritten search query:", 1)[0].strip()


@dataclass
class OraclePipelineHarness:
    db: Session
    pipeline: SearchPipeline
    provider: Mock
    retrieval: Mock
    session_id: UUID
    collection_id: UUID
    user_id: UUID
    corpus: list
    repo: ConversationRepository

    def rewrite_prompts(self) -> list[str]:
        return [
            call.kwargs["prompt"]
            for call in self.provider.generate_text.call_args_list
            if _is_rewrite_prompt(call.kwargs.get("prompt", ""))
        ]

    def generation_prompts(self) -> list[str]:
        return [
            call.kwargs["prompt"]
            for call in self.provider.generate_text.call_args_list
            if not _is_rewrite_prompt(call.kwargs.get("prompt", ""))
        ]

    async def turn(self, question: str) -> str:
        history = self.repo.complete_qa_pairs_newest_first(self.session_id)
        cfg = RagPipelineConfig.from_profile(profile_for_runtime(self.pipeline.settings))
        result = await self.pipeline.run(
            PipelineRequest(
                question=question,
                collection_id=self.collection_id,
                user_id=self.user_id,
                history_pairs=history,
            ),
            cfg,
        )
        self.repo.save_turn(
            self.session_id,
            ConversationMessageInput(
                session_id=self.session_id,
                content=question,
                role=MessageRole.USER,
                message_type=MessageType.QUESTION,
            ),
            result,
        )
        return result.answer


@pytest.fixture
async def oracle_harness() -> AsyncIterator[OraclePipelineHarness]:
    engine = create_engine(
        "sqlite+pysqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _fk(connection, _record) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(
        engine,
        tables=[
            m.__table__
            for m in (
                LLMProvider,
                LLMModel,
                User,
                Collection,
                ConversationSession,
                ConversationMessage,
                ConversationSummary,
            )
        ],
    )
    user_id, collection_id, session_id = uuid4(), uuid4(), uuid4()
    with Session(engine) as db:
        collection = Collection(
            id=collection_id,
            name="Atlas financial documents",
            vector_db_name="atlas_fixture",
            status=CollectionStatus.COMPLETED,
            is_private=True,
        )
        db.add_all(
            [
                User(id=user_id, ibm_id="oracle-fixture", email="oracle@example.test", name="Oracle fixture"),
                collection,
                ConversationSession(
                    id=session_id,
                    user_id=user_id,
                    collection_id=collection_id,
                    session_name="Oracle session",
                ),
            ]
        )
        db.commit()

        settings = SimpleNamespace(
            vector_db="milvus",
            enable_reranking=False,
            number_of_results=40,
            generation_top_k=8,
            rag_debug_write_files=False,
            rag_prompt_template="EVIDENCE:\n{context}\nQUESTION:\n{question}",
            max_context_length=1024,
            search_model_profile="local_fixture",
        )
        templates = PromptTemplateService(db)
        templates.repository = Mock()
        template = SimpleNamespace(id=uuid4(), context_strategy=None, max_context_length=None)
        templates.repository.get_by_id.return_value = template

        def _default_generate(*, prompt: str, **_: object) -> str:
            if _is_rewrite_prompt(prompt):
                return _follow_up_from_rewrite_prompt(prompt)
            return "Grounded fixture answer."

        provider = Mock()
        provider.generate_text = Mock(side_effect=_default_generate)
        corpus = [
            result_for(FISCAL_2024, "atlas-24"),
            result_for(FISCAL_2025, "atlas-25"),
        ]
        retrieval = Mock(return_value=corpus)

        with patch("rag_solution.services.pipeline_service.VectorStoreFactory"):
            pipeline_service = PipelineService(db, settings, prompt_template_service=templates)
        pipeline_id = uuid4()
        pipeline_service.get_default_pipeline = Mock(return_value=SimpleNamespace(id=pipeline_id))
        pipeline_service._validate_configuration = Mock(return_value=(None, {}, provider))
        pipeline_service._get_templates = Mock(return_value=(template, None))

        def _bind(context):
            context.pipeline_id = pipeline_id
            context.llm_parameters = {}
            context.llm_provider = provider
            context.rag_template = template

        pipeline_service.bind_search_config = _bind
        pipeline_service.retrieve_documents_by_id = retrieval
        pipeline_service.generate_document_metadata = Mock(
            side_effect=lambda results, _collection: [
                SimpleNamespace(document_name=entry.chunk.chunk_id) for entry in results
            ]
        )

        collection_service = Mock()
        collection_service.get_collection.return_value = collection
        search_service = SearchService(db, settings, pipeline_service=pipeline_service)
        search_service._collection_service = collection_service
        search_service._chain_of_thought_service = Mock()

        pipeline = SearchPipeline(settings, pipeline_service, search_service)
        yield OraclePipelineHarness(
            db=db,
            pipeline=pipeline,
            provider=provider,
            retrieval=retrieval,
            session_id=session_id,
            collection_id=collection_id,
            user_id=user_id,
            corpus=corpus,
            repo=ConversationRepository(db),
        )
    engine.dispose()


class TestFollowUpRetrievalOracle:
    async def test_follow_up_uses_rewritten_query_for_retrieval_only(
        self, oracle_harness: OraclePipelineHarness
    ) -> None:
        h = oracle_harness
        await h.turn(QUESTION_2024)
        h.retrieval.reset_mock()
        h.provider.generate_text.reset_mock()
        canonical = "What was Atlas FY2025 net income?"

        def generate(*, prompt: str, **_: object) -> str:
            if _is_rewrite_prompt(prompt):
                return canonical
            return "Grounded fixture answer."

        h.provider.generate_text.side_effect = generate
        h.retrieval.return_value = [h.corpus[1]]
        await h.turn(QUESTION_2025)
        assert len(h.rewrite_prompts()) == 1
        h.retrieval.assert_called_once()
        assert h.retrieval.call_args.kwargs["query"] == canonical
        prompts = h.generation_prompts()
        assert len(prompts) == 1 and FISCAL_2025 in prompts[0]
        assert prompts[0].endswith(QUESTION_2025)

    async def test_multi_year_comparison_retrieval_oracle_c03(self, oracle_harness: OraclePipelineHarness) -> None:
        h = oracle_harness

        def retrieve(*, query, collection_id, top_k):
            assert collection_id == h.collection_id
            assert top_k > 0
            return [item for item, year in zip(h.corpus, ("2024", "2025"), strict=True) if year in query]

        def generate(*, prompt: str, **_: object) -> str:
            if _is_rewrite_prompt(prompt):
                follow_up = _follow_up_from_rewrite_prompt(prompt)
                if QUESTION_COMPARE in follow_up or QUESTION_COMPARE in prompt:
                    return "Atlas FY2024 FY2025 net income increase"
                if QUESTION_2025 in follow_up or QUESTION_2025 in prompt:
                    return "Atlas FY2025 net income"
                return follow_up
            if FISCAL_2024 in prompt and FISCAL_2025 in prompt:
                return "Atlas net income increased by CAD 4 million."
            if FISCAL_2024 in prompt:
                return "CAD 10 million."
            if FISCAL_2025 in prompt:
                return "CAD 14 million."
            raise AssertionError(f"unexpected prompt: {prompt!r}")

        h.retrieval.side_effect = retrieve
        h.provider.generate_text.side_effect = generate
        assert (await h.turn(QUESTION_2024)) == "CAD 10 million."
        assert (await h.turn(QUESTION_2025)) == "CAD 14 million."
        assert (await h.turn(QUESTION_COMPARE)) == "Atlas net income increased by CAD 4 million."
        assert h.retrieval.call_count == 3
        assert len(h.generation_prompts()) == 3
        last_prompt = h.generation_prompts()[-1]
        assert FISCAL_2024 in last_prompt and FISCAL_2025 in last_prompt
