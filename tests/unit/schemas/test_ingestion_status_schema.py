"""Schema mapping for ingestion status and error fields."""

from uuid import uuid4

import pytest

from rag_solution.schemas.collection_schema import (
    CollectionStatus,
    FileInfo,
    collection_error_from_files,
    ingestion_error_from_metadata,
    ingestion_status_from_metadata,
)

pytestmark = pytest.mark.unit


def test_ingestion_status_from_metadata() -> None:
    assert ingestion_status_from_metadata({"ingestion_status": "processing"}) == "processing"
    assert ingestion_status_from_metadata({}) is None
    assert ingestion_status_from_metadata(None) is None


def test_ingestion_error_from_metadata() -> None:
    assert ingestion_error_from_metadata({"ingestion_error": "Docling failed"}) == "Docling failed"
    assert ingestion_error_from_metadata({"ingestion_status": "error"}) is None


def test_collection_error_from_files() -> None:
    files = [
        FileInfo(id=uuid4(), filename="ok.txt", status="completed"),
        FileInfo(id=uuid4(), filename="bad.pdf", status="error", error_message="Invalid PDF"),
    ]
    assert collection_error_from_files(CollectionStatus.ERROR, files) == "Invalid PDF"
    assert collection_error_from_files(CollectionStatus.COMPLETED, files) is None
