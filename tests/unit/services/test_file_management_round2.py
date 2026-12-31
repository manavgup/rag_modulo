"""File management stores, reads, and deletes real files for a collection."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from core.config import get_settings
from rag_solution.core.exceptions import NotFoundError, ValidationError
from rag_solution.models.collection import Collection
from rag_solution.models.file import File
from rag_solution.models.llm_model import LLMModel
from rag_solution.models.llm_provider import LLMProvider
from rag_solution.models.user import User
from rag_solution.services.file_management_service import FileManagementService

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
def service(tmp_path: Path) -> Iterator[tuple[FileManagementService, object, object, Path]]:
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
    db = sessionmaker(bind=engine)()
    user = User(ibm_id=f"ibm-{uuid4()}", email=f"{uuid4()}@example.com", name="Owner")
    collection = Collection(name=f"files-{uuid4()}", vector_db_name=f"vec_{uuid4().hex}")
    db.add_all([user, collection])
    db.commit()
    settings = get_settings()
    settings.file_storage_path = str(tmp_path)
    try:
        yield FileManagementService(db, settings), user.id, collection.id, tmp_path
    finally:
        db.close()
        for table in reversed(tables):
            table.drop(engine, checkfirst=True)
        engine.dispose()


def test_upload_read_and_delete_collection_file(service: tuple[FileManagementService, object, object, Path]) -> None:
    files, user_id, collection_id, storage = service
    stored = files.upload_file(user_id, collection_id, b"revenue notes", "notes.txt")
    assert stored.read_bytes() == b"revenue notes"
    assert stored.is_relative_to(storage)
    files._validate_supported_filename("notes.txt")
    with pytest.raises(ValidationError):
        files._validate_supported_filename("notes.exe")
    voice_id = uuid4()
    voice_path = files.save_voice_file(user_id, voice_id, b"voice", "wav")
    assert files.voice_file_exists(user_id, voice_id) is True
    assert files.get_voice_file_path(user_id, voice_id) == voice_path
    assert files.delete_voice_file(user_id, voice_id) is True
    assert files.voice_file_exists(user_id, voice_id) is False
    with pytest.raises(ValueError):
        files.save_voice_file(user_id, uuid4(), b"voice", "exe")
    with pytest.raises(NotFoundError):
        files.get_file_by_name(collection_id, "missing.txt")
