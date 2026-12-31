"""Collection repository for managing collection entities in the database."""

import builtins
import logging
import os
from typing import Any
from uuid import UUID

from pydantic import UUID4
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from rag_solution.core.exceptions import AlreadyExistsError, NotFoundError, ValidationError
from rag_solution.models.collection import Collection
from rag_solution.models.user_collection import UserCollection
from rag_solution.schemas.collection_schema import (
    CollectionInput,
    CollectionOutput,
    CollectionStatus,
    FileInfo,
    collection_error_from_files,
    ingestion_error_from_metadata,
    ingestion_status_from_metadata,
)

logger = logging.getLogger(__name__)


class CollectionRepository:
    """Repository for managing Collection entities in the database."""

    def __init__(self: Any, db: Session) -> None:
        """
        Initialize the CollectionRepository.

        Args:
            db (Session): The database session.
        """
        self.db = db

    def create(self, collection: CollectionInput, vector_db_name: str) -> CollectionOutput:
        """
        Create a new collection in the database.

        Args:
            collection (CollectionInput): The collection data to create.
            vector_db_name (str): The name to use in the vector database.

        Returns:
            CollectionInDB: The created collection.

        Raises:
            SQLAlchemyError: If there's an error during database operations.
        """
        try:
            # Create the collection
            db_collection = Collection(
                name=collection.name,
                vector_db_name=vector_db_name,
                is_private=collection.is_private,
                status=collection.status,
            )
            self.db.add(db_collection)
            self.db.flush()  # Flush to get the collection ID

            # After flush, db_collection should have an ID
            assert db_collection.id is not None, "Collection should have an ID after flush"

            # Create user-collection relationships
            if collection.users:
                for user_id in collection.users:
                    user_collection = UserCollection(user_id=user_id, collection_id=db_collection.id)
                    self.db.add(user_collection)

            self.db.commit()
            # Refresh with relationships loaded
            refreshed_collection = (
                self.db.query(Collection)
                .options(joinedload(Collection.users), joinedload(Collection.files))
                .filter(Collection.id == db_collection.id)
                .first()
            )
            if refreshed_collection is None:
                raise NotFoundError(resource_type="Collection", resource_id="unknown")
            return self._collection_to_output(refreshed_collection)
        except (NotFoundError, AlreadyExistsError, ValidationError):
            self.db.rollback()
            raise
        except SQLAlchemyError as e:
            self.db.rollback()
            logger.error("Error creating collection: %s", str(e))
            raise

    def get(self, collection_id: UUID4) -> CollectionOutput:
        """
        Retrieve a collection by its ID.

        Args:
            collection_id (UUID): The ID of the collection to retrieve.

        Returns:
            CollectionOutput: The collection.

        Raises:
            NotFoundError: If the collection does not exist.
            SQLAlchemyError: If there's a database error.
        """
        try:
            collection = (
                self.db.query(Collection)
                .options(joinedload(Collection.users), joinedload(Collection.files))
                .filter(Collection.id == collection_id)
                .first()
            )
            if not collection:
                raise NotFoundError(resource_type="Collection", resource_id=str(collection_id))
            return self._collection_to_output(collection)
        except (NotFoundError, AlreadyExistsError, ValidationError):
            self.db.rollback()
            raise
        except SQLAlchemyError as e:
            logger.error("Error getting collection %s: %s", str(collection_id), str(e))
            raise

    def get_by_id_scalar(self, collection_id: UUID) -> Collection | None:
        """Get collection without loading relationships. For pipeline use."""
        return self.db.query(Collection).filter(Collection.id == collection_id).first()

    def update_status(self, collection_id: UUID4, status: CollectionStatus) -> None:
        """Update collection status without loading users or files."""
        try:
            updated = (
                self.db.query(Collection)
                .filter(Collection.id == collection_id)
                .update({"status": status}, synchronize_session=False)
            )
            if updated == 0:
                raise NotFoundError(resource_type="Collection", resource_id=str(collection_id))
            self.db.commit()
        except NotFoundError:
            self.db.rollback()
            raise
        except SQLAlchemyError as e:
            self.db.rollback()
            logger.error("Error updating collection %s status: %s", str(collection_id), str(e))
            raise

    def get_user_collections(self, user_id: UUID4) -> list[CollectionOutput]:
        """Get all collections for a specific user.

        Args:
            user_id: The UUID of the user

        Returns:
            List of CollectionOutput objects for the user

        Raises:
            SQLAlchemyError: If there's a database error
        """
        try:
            collections = (
                self.db.query(Collection)
                .options(joinedload(Collection.users), joinedload(Collection.files))
                .join(UserCollection)
                .filter(UserCollection.user_id == user_id)
                .all()
            )
            return [self._collection_to_output(collection) for collection in collections]
        except (NotFoundError, AlreadyExistsError, ValidationError):
            self.db.rollback()
            raise
        except SQLAlchemyError as e:
            logger.error("Error getting collections for user %s: %s", str(user_id), str(e))
            raise

    def get_by_name(self, name: str) -> CollectionOutput | None:
        """Get a collection by name.

        Args:
            name: Collection name to search for

        Returns:
            CollectionOutput if found, None if not found
        """
        try:
            collection = (
                self.db.query(Collection)
                .options(joinedload(Collection.users), joinedload(Collection.files))
                .filter(Collection.name == name)
                .first()
            )
            if not collection:
                return None
            return self._collection_to_output(collection)
        except SQLAlchemyError as e:
            logger.error("Error getting collection by name %s: %s", name, str(e))
            raise

    def update(self, collection_id: UUID4, collection_update: dict) -> CollectionOutput:
        """
        Update an existing collection.

        Args:
            collection_id (UUID): The ID of the collection to update.
            collection_update (dict): The updated collection data.

        Returns:
            CollectionOutput: The updated collection.

        Raises:
            NotFoundError: If collection not found
            SQLAlchemyError: If there's an error during database operations.
        """
        try:
            collection = (
                self.db.query(Collection)
                .options(joinedload(Collection.users), joinedload(Collection.files))
                .filter(Collection.id == collection_id)
                .first()
            )
            if not collection:
                raise NotFoundError(resource_type="Collection", resource_id=str(collection_id))
            for key, value in collection_update.items():
                setattr(collection, key, value)
            self.db.commit()
            # Refresh with relationships loaded
            collection = (
                self.db.query(Collection)
                .options(joinedload(Collection.users), joinedload(Collection.files))
                .filter(Collection.id == collection_id)
                .first()
            )
            if collection is None:
                raise NotFoundError(resource_type="Collection", resource_id=str(collection_id))
            return self._collection_to_output(collection)
        except (NotFoundError, AlreadyExistsError, ValidationError):
            self.db.rollback()
            raise
        except SQLAlchemyError as e:
            logger.error("Error updating collection %s: %s", str(collection_id), str(e))
            self.db.rollback()
            raise

    def delete(self, collection_id: UUID4) -> bool:
        """
        Delete a collection by its ID.

        Args:
            collection_id (UUID): The ID of the collection to delete.

        Returns:
            bool: True if the collection was deleted, False if not found.

        Raises:
            SQLAlchemyError: If there's an error during database operations.
        """
        try:
            collection = self.db.query(Collection).filter(Collection.id == collection_id).first()
            if collection:
                self.db.delete(collection)
                self.db.commit()
                return True
            return False
        except (NotFoundError, AlreadyExistsError, ValidationError):
            self.db.rollback()
            raise
        except SQLAlchemyError as e:
            logger.error("Error deleting collection %s: %s", str(collection_id), str(e))
            self.db.rollback()
            raise

    def list(self, skip: int = 0, limit: int = 100) -> list[CollectionOutput]:
        """List collections with pagination.

        Args:
            skip: Number of records to skip
            limit: Maximum number of records to return

        Returns:
            List of CollectionOutput objects

        Raises:
            SQLAlchemyError: If there's a database error
        """
        try:
            collections = (
                self.db.query(Collection)
                .options(joinedload(Collection.users), joinedload(Collection.files))
                .offset(skip)
                .limit(limit)
                .all()
            )
            return [self._collection_to_output(collection) for collection in collections]
        except (NotFoundError, AlreadyExistsError, ValidationError):
            self.db.rollback()
            raise
        except SQLAlchemyError as e:
            logger.error("Error listing collections: %s", str(e))
            raise

    def get_all_collections(self) -> builtins.list[Collection]:
        """
        Get all collections from the database.

        Returns:
            list[Collection]: List of all Collection entities

        Raises:
            SQLAlchemyError: If there's an error during database operations
        """
        try:
            collections = self.db.query(Collection).all()
            logger.info("Retrieved %d collections from database", len(collections))
            return collections
        except SQLAlchemyError as e:
            logger.error("Error retrieving all collections: %s", str(e))
            raise

    @staticmethod
    def _get_file_size(file_path: str | None) -> int | None:
        """
        Get file size in bytes, return None if file doesn't exist or path is None.

        Args:
            file_path: Path to the file

        Returns:
            File size in bytes or None if file doesn't exist/accessible
        """
        if not file_path:
            return None
        try:
            return os.path.getsize(file_path) if os.path.exists(file_path) else None
        except (OSError, TypeError) as e:
            logger.warning("Unable to get file size for %s: %s", file_path, str(e))
            return None

    @staticmethod
    def _collection_to_output(collection: Collection) -> CollectionOutput:
        files = [
            FileInfo(
                id=file.id,
                filename=file.filename,
                file_size_bytes=CollectionRepository._get_file_size(file.file_path),
                document_id=file.document_id,  # Include document_id for chunk counting
                status=ingestion_status_from_metadata(file.file_metadata),
                error_message=ingestion_error_from_metadata(file.file_metadata),
            )
            for file in collection.files or []
        ]
        return CollectionOutput(
            id=collection.id,
            name=collection.name,
            vector_db_name=collection.vector_db_name,
            is_private=collection.is_private,
            created_at=collection.created_at,
            updated_at=collection.updated_at,
            files=files,
            user_ids=[user.user_id for user in collection.users or []],
            status=collection.status,
            error_message=collection_error_from_files(collection.status, files),
        )
