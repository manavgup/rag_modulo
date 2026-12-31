"""Provider management commands for RAG CLI.

This module implements CLI commands for managing LLM providers including
creation, configuration, testing, and deletion operations.
"""

from typing import Any

from rag_solution.cli.client import RAGAPIClient
from rag_solution.cli.config import RAGConfig
from rag_solution.cli.exceptions import APIError, AuthenticationError, RAGCLIError

from .base import BaseCommand, CommandResult


class ProviderCommands(BaseCommand):
    """Commands for provider management operations.

    This class implements all provider-related CLI commands,
    providing methods to interact with the providers API.
    """

    def __init__(self, api_client: RAGAPIClient, config: RAGConfig | None = None) -> None:
        """Initialize provider commands.

        Args:
            api_client: HTTP API client instance
            config: Optional configuration settings
        """
        super().__init__(api_client, config)

    def list_providers(self, user_id: str | None = None) -> CommandResult:
        """List LLM providers for the current user.

        Args:
            user_id: Optional user ID (defaults to current user)

        Returns:
            CommandResult with providers data
        """
        self._require_authentication()

        try:
            # Get current user if not specified
            if not user_id:
                current_user = self.api_client.get("/api/auth/me")
                user_id = current_user["id"]

            response = self.api_client.get(f"/api/users/{user_id}/llm-providers")

            return self._create_success_result(data=response, message=f"Found {len(response)} providers")

        except (APIError, AuthenticationError, RAGCLIError) as e:
            return self._handle_api_error(e)

    def create_provider(
        self,
        name: str,
        provider_type: str,
        api_key: str | None = None,
        endpoint: str | None = None,
        model: str | None = None,
        user_id: str | None = None,
    ) -> CommandResult:
        """Create a new provider configuration.

        Args:
            name: Provider name/identifier
            provider_type: Type of provider (openai, anthropic, watsonx, etc.)
            api_key: API key for the provider
            endpoint: Custom endpoint URL
            model: Default model to use
            user_id: Optional user ID (defaults to current user)

        Returns:
            CommandResult with created provider data
        """
        self._require_authentication()

        try:
            # Get current user if not specified
            if not user_id:
                current_user = self.api_client.get("/api/auth/me")
                user_id = current_user["id"]

            data: dict[str, Any] = {
                "name": name,
                "provider_type": provider_type,
                "user_id": user_id,
            }

            if api_key:
                data["api_key"] = api_key
            if endpoint:
                data["endpoint"] = endpoint
            if model:
                data["model"] = model

            response = self.api_client.post(f"/api/users/{user_id}/llm-providers", data=data)

            return self._create_success_result(data=response, message=f"Provider '{name}' created successfully")

        except (APIError, AuthenticationError, RAGCLIError) as e:
            return self._handle_api_error(e)

    def get_provider(self, provider_id: str, user_id: str | None = None) -> CommandResult:
        """Get provider details.

        Args:
            provider_id: Provider identifier
            user_id: Optional user ID (defaults to current user)

        Returns:
            CommandResult with provider details
        """
        self._require_authentication()

        try:
            # Get current user if not specified
            if not user_id:
                current_user = self.api_client.get("/api/auth/me")
                user_id = current_user["id"]

            response = self.api_client.get(f"/api/users/{user_id}/llm-providers/{provider_id}")

            return self._create_success_result(data=response, message="Provider details retrieved successfully")

        except (APIError, AuthenticationError, RAGCLIError) as e:
            return self._handle_api_error(e)

    def update_provider(
        self,
        provider_id: str,
        api_key: str | None = None,
        endpoint: str | None = None,
        model: str | None = None,
        active: bool | None = None,
    ) -> CommandResult:
        """Update provider configuration.

        Args:
            provider_id: Provider identifier
            api_key: New API key
            endpoint: New endpoint URL
            model: New default model
            active: New active status

        Returns:
            CommandResult with updated provider data
        """
        self._require_authentication()

        try:
            data: dict[str, Any] = {}
            if api_key:
                data["api_key"] = api_key
            if endpoint:
                data["endpoint"] = endpoint
            if model:
                data["model"] = model
            if active is not None:
                data["active"] = active

            if not data:
                return self._create_error_result(message="No updates provided", error_code="NO_UPDATES")

            response = self.api_client.put(f"/api/providers/{provider_id}", data=data)

            return self._create_success_result(data=response, message="Provider updated successfully")

        except (APIError, AuthenticationError, RAGCLIError) as e:
            return self._handle_api_error(e)

    def delete_provider(
        self, provider_id: str, force: bool = False, migrate_pipelines_to: str | None = None
    ) -> CommandResult:
        """Delete a provider.

        Args:
            provider_id: Provider identifier
            force: Force deletion without confirmation
            migrate_pipelines_to: Provider ID to migrate pipelines to

        Returns:
            CommandResult with deletion status
        """
        self._require_authentication()

        try:
            params: dict[str, Any] = {}
            if force:
                params["force"] = True
            if migrate_pipelines_to:
                params["migrate_pipelines_to"] = migrate_pipelines_to

            response = self.api_client.delete(f"/api/providers/{provider_id}", params=params)

            return self._create_success_result(data=response, message="Provider deleted successfully")

        except (APIError, AuthenticationError, RAGCLIError) as e:
            return self._handle_api_error(e)

    def test_provider(self, provider_id: str, test_query: str | None = None, verbose: bool = False) -> CommandResult:
        """Test provider connection and functionality.

        Args:
            provider_id: Provider identifier
            test_query: Optional test query to send
            verbose: Include detailed test results

        Returns:
            CommandResult with test results
        """
        self._require_authentication()

        try:
            data: dict[str, Any] = {"verbose": verbose}
            if test_query:
                data["test_query"] = test_query

            response = self.api_client.post(f"/api/providers/{provider_id}/test", data=data)

            test_status = response.get("status", "unknown")
            message = f"Provider test: {test_status}"

            if test_status.lower() == "success":
                return self._create_success_result(data=response, message=message)
            else:
                return self._create_error_result(message=message, error_code="PROVIDER_TEST_FAILED", data=response)

        except (APIError, AuthenticationError, RAGCLIError) as e:
            return self._handle_api_error(e)
