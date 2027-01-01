"""Pipeline service creates, updates, defaults, and deletes user pipelines."""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from core.config import get_settings
from rag_solution.core.exceptions import NotFoundError
from rag_solution.models.collection import Collection
from rag_solution.models.file import File
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.pipeline import PipelineConfig
from rag_solution.models.prompt_template import PromptTemplate
from rag_solution.models.user import User
from rag_solution.models.user_collection import UserCollection
from rag_solution.schemas.pipeline_schema import PipelineConfigInput
from rag_solution.services.pipeline_service import PipelineService

pytestmark = pytest.mark.unit

POSTGRES_URL = os.environ.get(
    "RAG_TEST_POSTGRES_URL",
    "postgresql://raguser:ragpass@localhost:5432/rag_round2",
)


def _postgres_available() -> bool:
    try:
        engine = create_engine(POSTGRES_URL)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        engine.dispose()
        return True
    except Exception:
        return False


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[PipelineService, object, object]]:
    monkeypatch.setattr(
        "vectordbs.factory.VectorStoreFactory.get_datastore",
        lambda _self, _name: type(
            "Store",
            (),
            {
                "retrieve_documents": lambda *_args, **_kwargs: _retrieved(),
                "create_collection": lambda *_args, **_kwargs: None,
                "collection_exists": lambda *_args, **_kwargs: True,
            },
        )(),
    )
    if _postgres_available():
        engine = create_engine(POSTGRES_URL)
    else:
        engine = create_engine(
            "sqlite+pysqlite://",
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
        engine.dialect.type_compiler_instance.visit_UUID = lambda _type, **_kw: "CHAR(32)"
        engine.dialect.type_compiler_instance.visit_JSONB = lambda _type, **_kw: "JSON"

        @event.listens_for(engine, "connect")
        def _fk(dbapi_connection, _record):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")

    tables = [
        LLMProvider.__table__,
        LLMModel.__table__,
        User.__table__,
        Collection.__table__,
        UserCollection.__table__,
        File.__table__,
        PromptTemplate.__table__,
        PipelineConfig.__table__,
    ]
    for table in reversed(tables):
        table.drop(engine, checkfirst=True)
    for table in tables:
        table.create(engine, checkfirst=True)
    db = sessionmaker(bind=engine)()
    user = User(ibm_id=f"ibm-{uuid4()}", email=f"{uuid4()}@example.com", name="Owner")
    provider = LLMProvider(name=f"provider-{uuid4()}", base_url="http://localhost", api_key="test-key")
    db.add_all([user, provider])
    db.commit()
    try:
        yield PipelineService(db, get_settings()), user.id, provider.id
    finally:
        db.close()
        for table in reversed(tables):
            table.drop(engine, checkfirst=True)
        engine.dispose()


def _retrieved():
    from vectordbs.data_types import DocumentChunkWithScore, QueryResult

    return [
        QueryResult(
            chunk=DocumentChunkWithScore(text="Quarterly revenue was 42 million.", document_id="doc-1"),
            score=0.91,
        )
    ]


def _input(user_id, provider_id, name: str) -> PipelineConfigInput:
    return PipelineConfigInput(
        name=name,
        embedding_model="test-embedding",
        user_id=user_id,
        provider_id=provider_id,
    )


def test_pipeline_lifecycle(service: tuple[PipelineService, object, object]) -> None:
    pipelines, user_id, provider_id = service
    created = pipelines.create_pipeline(_input(user_id, provider_id, "default search"))
    assert pipelines.get_pipeline_config(created.id).name == "default search"
    assert any(item.id == created.id for item in pipelines.get_user_pipelines(user_id))
    updated = pipelines.update_pipeline(created.id, _input(user_id, provider_id, "renamed search"))
    assert updated.name == "renamed search"
    defaulted = pipelines.set_default_pipeline(created.id)
    assert defaulted.is_default is True
    assert pipelines.get_default_pipeline(user_id) is not None
    assert pipelines.delete_pipeline(created.id) is True
    with pytest.raises(NotFoundError):
        pipelines.get_pipeline_config(created.id)


def test_pipeline_rejects_missing_records_and_provider(service: tuple[PipelineService, object, object]) -> None:
    pipelines, user_id, provider_id = service
    missing = uuid4()
    with pytest.raises(NotFoundError):
        pipelines.get_pipeline_config(missing)
    with pytest.raises(NotFoundError):
        pipelines.delete_pipeline(missing)
    with pytest.raises(NotFoundError):
        pipelines.set_default_pipeline(missing)
    with pytest.raises(NotFoundError):
        pipelines.create_pipeline(_input(user_id, uuid4(), "bad provider"))
    created = pipelines.create_pipeline(_input(user_id, provider_id, "validate me"))
    result = pipelines.validate_pipeline(created.id)
    assert result.success is True
    with pytest.raises(NotFoundError):
        pipelines.validate_pipeline(missing)
    with pytest.raises(NotFoundError):
        pipelines.test_pipeline(missing, "revenue")
    with pytest.raises(ValueError):
        pipelines.retrieve_documents_by_id("revenue", missing)
    collection = Collection(name=f"retr-{uuid4()}", vector_db_name=f"vec_{uuid4().hex}")
    pipelines.db.add(collection)
    pipelines.db.commit()
    assert pipelines.retrieve_documents_by_id("revenue", collection.id)


@pytest.mark.asyncio
async def test_pipeline_initializes_and_loads_an_empty_collection(
    service: tuple[PipelineService, object, object],
) -> None:
    pipelines, user_id, _provider_id = service
    collection = Collection(name=f"load-{uuid4()}", vector_db_name=f"vec_{uuid4().hex}")
    pipelines.db.add(collection)
    pipelines.db.commit()
    await pipelines.initialize(collection.vector_db_name, collection.id)
    await pipelines._load_documents(None)
    await pipelines._load_documents(collection.id)
    from rag_solution.core.exceptions import ConfigurationError

    with pytest.raises(ConfigurationError):
        await pipelines._load_documents(uuid4())
    assert await pipelines._apply_reranking("revenue", [], user_id) == []
    pipelines.settings.enable_reranking = True
    pipelines.settings.reranker_type = "simple"
    reranked = await pipelines._apply_reranking("revenue", _retrieved(), user_id)
    assert reranked
    with pytest.raises(Exception):
        pipelines._get_templates(user_id)
    pipelines.settings.rag_debug_write_files = True
    assert pipelines.retrieve_documents_by_id("revenue", collection.id)
    assert pipelines._prepare_query("  Revenue AND profit  ") == "Revenue profit"
    assert pipelines.generate_document_metadata([], uuid4()) == []
    pipelines.settings.enable_reranking = False
    assert pipelines.get_reranker(user_id) is None
    pipelines.settings.enable_reranking = True
    pipelines.settings.reranker_type = "simple"
    assert pipelines.get_reranker(user_id) is not None
    pipelines.settings.reranker_type = "llm"
    assert pipelines.get_reranker(user_id) is not None
