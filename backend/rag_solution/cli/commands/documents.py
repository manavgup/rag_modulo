"""Document management commands for RAG CLI.

This module implements CLI commands for managing documents including
upload, listing, update, delete, and batch operations.
"""

from pathlib import Path
from typing import Any

from rag_solution.cli.exceptions import RAGCLIError

from .base import BaseCommand, CommandResult


class DocumentCommands(BaseCommand):
    """Commands for document management operations.

    This class implements all document-related CLI commands,
    providing methods to interact with the documents API.
    """

    def list_documents(
        self, collection_id: str | None = None, status: str | None = None, limit: int = 50
    ) -> CommandResult:
        """List documents in the system.

        Args:
            collection_id: Filter by collection
            status: Filter by document status
            limit: Maximum number of documents to return

        Returns:
            CommandResult with documents data
        """
        self._require_authentication()

        try:
            params: dict[str, Any] = {"limit": limit}
            if collection_id:
                params["collection_id"] = collection_id
            if status:
                params["status"] = status

            response = self.api_client.get("/api/files", params=params)

            return self._create_success_result(data=response, message=f"Found {response.get('total', 0)} documents")

        except Exception as e:  # pylint: disable=broad-exception-caught
            return self._handle_api_error(e)

    def upload_document(
        self, file_path: str | Path, collection_id: str, metadata: dict[str, Any] | None = None
    ) -> CommandResult:
        """Upload a document to a collection.

        Args:
            file_path: Path to the document file
            collection_id: Target collection ID
            metadata: Optional document metadata

        Returns:
            CommandResult with upload status
        """
        self._require_authentication()

        try:
            file_path = Path(file_path)
            if not file_path.exists():
                return self._create_error_result(message=f"File not found: {file_path}", error_code="FILE_NOT_FOUND")

            # Get current user ID from auth middleware
            try:
                current_user = self.api_client.get("/api/auth/me")
                user_id = current_user["uuid"]
                if not user_id:
                    raise RAGCLIError("No user UUID returned from authentication")
            except (KeyError, TypeError, ValueError, RAGCLIError) as e:
                raise RAGCLIError(f"Failed to get user ID from authentication: {e}") from e

            # Send collection_id as query parameter according to the FastAPI route
            params = {"collection_id": collection_id}
            data: dict[str, Any] = {}

            if metadata:
                data.update(metadata)

            # Use the correct API endpoint from user_routes/file_routes.py
            response = self.api_client.post_file(f"/api/users/{user_id}/files", file_path, data=data, params=params)

            return self._create_success_result(
                data=response, message=f"Document '{file_path.name}' uploaded successfully"
            )

        except Exception as e:  # pylint: disable=broad-exception-caught
            return self._handle_api_error(e)

    def get_document(self, document_id: str) -> CommandResult:
        """Get document details.

        Args:
            document_id: Document identifier

        Returns:
            CommandResult with document details
        """
        self._require_authentication()

        try:
            response = self.api_client.get(f"/api/files/{document_id}")

            return self._create_success_result(data=response, message="Document details retrieved successfully")

        except Exception as e:  # pylint: disable=broad-exception-caught
            return self._handle_api_error(e)

    def delete_document(self, document_id: str, force: bool = False) -> CommandResult:
        """Delete a document.

        Args:
            document_id: Document identifier
            force: Force deletion without confirmation

        Returns:
            CommandResult with deletion status
        """
        self._require_authentication()

        try:
            params = {}
            if force:
                params["force"] = True

            response = self.api_client.delete(f"/api/files/{document_id}", params=params)

            return self._create_success_result(data=response, message="Document deleted successfully")

        except Exception as e:  # pylint: disable=broad-exception-caught
            return self._handle_api_error(e)
