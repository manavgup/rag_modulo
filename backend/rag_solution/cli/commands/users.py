"""User management commands for RAG CLI.

This module implements CLI commands for managing users including
creation, listing, updating, and batch operations.
"""

from typing import Any

from rag_solution.cli.client import RAGAPIClient
from rag_solution.cli.config import RAGConfig
from rag_solution.cli.exceptions import APIError, AuthenticationError, RAGCLIError

from .base import BaseCommand, CommandResult


class UserCommands(BaseCommand):
    """Commands for user management operations.

    This class implements all user-related CLI commands,
    providing methods to interact with the users API.
    """

    def __init__(self, api_client: RAGAPIClient, config: RAGConfig | None = None) -> None:
        """Initialize user commands.

        Args:
            api_client: HTTP API client instance
            config: Optional configuration settings
        """
        super().__init__(api_client, config)

    def list_users(self, role: str | None = None, team: str | None = None, active_only: bool = False) -> CommandResult:
        """List users in the system.

        Args:
            role: Filter by user role
            team: Filter by team membership
            active_only: Show only active users

        Returns:
            CommandResult with users data
        """
        self._require_authentication()

        try:
            params: dict[str, Any] = {}
            if role:
                params["role"] = role
            if team:
                params["team"] = team
            if active_only:
                params["active"] = True

            response = self.api_client.get("/api/users", params=params)

            return self._create_success_result(data=response, message=f"Found {response.get('total', 0)} users")

        except (APIError, AuthenticationError, RAGCLIError) as e:
            return self._handle_api_error(e)

    def create_user(self, email: str, name: str, role: str = "user", teams: list[str] | None = None) -> CommandResult:
        """Create a new user.

        Args:
            email: User email address
            name: User full name
            role: User role (user/admin)
            teams: Optional list of team assignments

        Returns:
            CommandResult with created user data
        """
        self._require_authentication()

        try:
            data: dict[str, Any] = {"email": email, "name": name, "role": role}

            if teams:
                data["teams"] = teams

            response = self.api_client.post("/api/users", data=data)

            return self._create_success_result(data=response, message=f"User '{email}' created successfully")

        except (APIError, AuthenticationError, RAGCLIError) as e:
            return self._handle_api_error(e)

    def get_user(self, user_identifier: str) -> CommandResult:
        """Get user details.

        Args:
            user_identifier: User ID or email address

        Returns:
            CommandResult with user details
        """
        self._require_authentication()

        try:
            # Check if identifier looks like an email
            endpoint = (
                f"/api/users/by-email/{user_identifier}" if "@" in user_identifier else f"/api/users/{user_identifier}"
            )

            response = self.api_client.get(endpoint)

            return self._create_success_result(data=response, message="User details retrieved successfully")

        except (APIError, AuthenticationError, RAGCLIError) as e:
            return self._handle_api_error(e)

    def update_user(
        self, user_id: str, name: str | None = None, role: str | None = None, active: bool | None = None
    ) -> CommandResult:
        """Update user details.

        Args:
            user_id: User identifier
            name: New user name
            role: New user role
            active: New active status

        Returns:
            CommandResult with updated user data
        """
        self._require_authentication()

        try:
            data: dict[str, Any] = {}
            if name:
                data["name"] = name
            if role:
                data["role"] = role
            if active is not None:
                data["active"] = active

            if not data:
                return self._create_error_result(message="No updates provided", error_code="NO_UPDATES")

            response = self.api_client.put(f"/api/users/{user_id}", data=data)

            return self._create_success_result(data=response, message="User updated successfully")

        except (APIError, AuthenticationError, RAGCLIError) as e:
            return self._handle_api_error(e)

    def delete_user(self, user_id: str, force: bool = False) -> CommandResult:
        """Delete a user.

        Args:
            user_id: User identifier
            force: Force deletion without confirmation

        Returns:
            CommandResult with deletion status
        """
        self._require_authentication()

        # Check for dry-run mode
        if self._is_dry_run():
            return self._create_dry_run_result(f"delete user {user_id}", {"user_id": user_id, "force": force})

        try:
            params: dict[str, Any] = {}
            if force:
                params["force"] = True

            response = self.api_client.delete(f"/api/users/{user_id}", params=params)

            return self._create_success_result(data=response, message="User deleted successfully")

        except (APIError, AuthenticationError, RAGCLIError) as e:
            return self._handle_api_error(e)
