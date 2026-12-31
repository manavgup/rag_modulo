"""File repository persistence against a real database session."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from rag_solution.core.exceptions import NotFoundError
from rag_solution.models.collection import Collection
from rag_solution.models.file import File
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.user import User
from rag_solution.repository.file_repository import FileRepository
from rag_solution.schemas.file_schema import FileInput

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
def db(tmp_path: Path) -> Iterator[Session]:
    if _postgres_available():
        engine = create_engine(POSTGRES_URL)
    else:
        engine = create_engine(
            "sqlite+pysqlite://",
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
        engine.dialect.type_compiler_instance.visit_UUID = lambda _type, **_kw: "CHAR(32)"

        @event.listens_for(engine, "connect")
        def _fk(dbapi_connection, _record):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")

    tables = [LLMProvider.__table__, LLMModel.__table__, User.__table__, Collection.__table__, File.__table__]
    for table in reversed(tables):
        table.drop(engine, checkfirst=True)
    for table in tables:
        table.create(engine, checkfirst=True)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        for table in reversed(tables):
            table.drop(engine, checkfirst=True)
        engine.dispose()


def _owner_and_collection(db: Session) -> tuple[User, Collection]:
    user = User(ibm_id=f"ibm-{uuid4()}", email=f"{uuid4()}@example.com", name="Owner")
    collection = Collection(name=f"files-{uuid4()}", vector_db_name=f"vec_{uuid4().hex}")
    db.add_all([user, collection])
    db.commit()
    db.refresh(user)
    db.refresh(collection)
    return user, collection


def test_create_get_list_update_and_delete_file(db: Session, tmp_path: Path) -> None:
    user, collection = _owner_and_collection(db)
    stored = tmp_path / "notes.txt"
    stored.write_text("revenue notes", encoding="utf-8")
    repo = FileRepository(db)
    created = repo.create(
        FileInput(
            collection_id=collection.id,
            filename="notes.txt",
            file_path=str(stored),
            file_type="txt",
            document_id="doc-1",
        ),
        user.id,
    )
    assert created.filename == "notes.txt"
    assert created.file_size_bytes == stored.stat().st_size
    assert repo.get(created.id).document_id == "doc-1"
    assert repo.get_file(collection.id, "notes.txt").id == created.id
    assert repo.get_file_by_name(collection.id, "notes.txt").id == created.id
    assert repo.get_file_by_document_id(collection.id, "doc-1").id == created.id
    assert repo.file_exists(collection.id, "notes.txt") is True
    assert [item.id for item in repo.get_files(collection.id)] == [created.id]
    assert [item.id for item in repo.get_collection_files(collection.id)] == [created.id]
    assert [item.id for item in repo.get_user_files(user.id)] == [created.id]

    updated = repo.update(
        created.id,
        FileInput(
            collection_id=collection.id,
            filename="renamed.txt",
            file_path=str(stored),
            file_type="txt",
            document_id="doc-1",
        ),
    )
    assert updated.filename == "renamed.txt"
    repo.delete(created.id)
    with pytest.raises(NotFoundError):
        repo.get(created.id)


def test_missing_file_lookups_raise_not_found(db: Session) -> None:
    _user, collection = _owner_and_collection(db)
    repo = FileRepository(db)
    missing = uuid4()
    with pytest.raises(NotFoundError):
        repo.get(missing)
    with pytest.raises(NotFoundError):
        repo.get_file(collection.id, "absent.txt")
    with pytest.raises(NotFoundError):
        repo.get_file_by_document_id(collection.id, "missing-doc")
    with pytest.raises(NotFoundError):
        repo.update(
            missing,
            FileInput(collection_id=collection.id, filename="x.txt", file_path="/tmp/x.txt", file_type="txt"),
        )
    with pytest.raises(NotFoundError):
        repo.delete(missing)
    assert repo.file_exists(collection.id, "absent.txt") is False
    assert repo.get_files(collection.id) == []


def test_ingestion_state_records_error_and_clears_it(db: Session) -> None:
    user, collection = _owner_and_collection(db)
    repo = FileRepository(db)
    created = repo.create(
        FileInput(
            collection_id=collection.id,
            filename="chunk.txt",
            file_path="/tmp/missing-chunk.txt",
            file_type="txt",
            document_id="doc-err",
        ),
        user.id,
    )
    assert created.file_size_bytes is None
    repo.set_ingestion_state(collection.id, ["doc-err"], "error", "parser failed")
    failed = repo.get(created.id)
    assert failed.status == "error"
    assert failed.error_message == "parser failed"
    repo.set_ingestion_state(collection.id, ["doc-err"], "completed")


@pytest.mark.xfail(strict=True, reason="bug: #1111")
def test_update_persists_metadata(db: Session, tmp_path: Path) -> None:
    user, collection = _owner_and_collection(db)
    stored = tmp_path / "meta.txt"
    stored.write_text("meta", encoding="utf-8")
    repo = FileRepository(db)
    created = repo.create(
        FileInput(
            collection_id=collection.id,
            filename="meta.txt",
            file_path=str(stored),
            file_type="txt",
        ),
        user.id,
    )
    from rag_solution.schemas.file_schema import FileMetadata

    updated = repo.update(
        created.id,
        FileInput(
            collection_id=collection.id,
            filename="meta.txt",
            file_path=str(stored),
            file_type="txt",
            metadata=FileMetadata(),
        ),
    )
    assert updated.metadata is not None
    done = repo.get(created.id)
    assert done.status == "completed"
    assert done.error_message is None
