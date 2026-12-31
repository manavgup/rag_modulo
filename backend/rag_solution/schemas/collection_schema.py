from datetime import datetime
from enum import Enum

from pydantic import UUID4, BaseModel, ConfigDict


class CollectionStatus(str, Enum):
    CREATED = "created"
    PROCESSING = "processing"
    COMPLETED = "completed"
    ERROR = "error"


def ingestion_status_from_metadata(metadata: object) -> str | None:
    if isinstance(metadata, dict):
        status = metadata.get("ingestion_status")
        if isinstance(status, str) and status:
            return status
    return None


def ingestion_error_from_metadata(metadata: object) -> str | None:
    if isinstance(metadata, dict):
        error = metadata.get("ingestion_error")
        if isinstance(error, str) and error:
            return error
    return None


class FileInfo(BaseModel):
    """
    File information schema for collection files.

    This schema represents metadata about files uploaded to a collection,
    including chunk count for vector search tracking.

    Attributes:
        id: Unique identifier for the file
        filename: Original filename of the uploaded file
        file_size_bytes: Size of the file in bytes (None if size unknown)
        chunk_count: Number of chunks this file has been split into for vector search (default: 0)
        document_id: Unique document ID used to track chunks in the vector store (None if not yet processed)
    """

    id: UUID4
    filename: str
    file_size_bytes: int | None = None
    chunk_count: int = 0
    document_id: str | None = None
    status: str | None = None
    error_message: str | None = None

    model_config = ConfigDict(from_attributes=True)


def collection_error_from_files(status: CollectionStatus, files: list[FileInfo]) -> str | None:
    if status != CollectionStatus.ERROR:
        return None
    for file_info in files:
        if file_info.error_message:
            return file_info.error_message
    return None


class CollectionInput(BaseModel):
    name: str
    is_private: bool
    users: list[UUID4] = []
    status: CollectionStatus = CollectionStatus.CREATED

    model_config = ConfigDict(
        from_attributes=True,
    )


class CollectionOutput(BaseModel):
    id: UUID4
    name: str
    vector_db_name: str
    is_private: bool
    created_at: datetime
    updated_at: datetime
    user_ids: list[UUID4] = []
    files: list[FileInfo] = []
    status: CollectionStatus
    error_message: str | None = None

    model_config = ConfigDict(from_attributes=True)


class CollectionInDB(BaseModel):
    id: UUID4
    name: str
    is_private: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
