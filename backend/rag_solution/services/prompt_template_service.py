import uuid
from datetime import datetime
from typing import Any

from pydantic import UUID4
from sqlalchemy.orm import Session

from core.custom_exceptions import NotFoundError, PromptTemplateNotFoundError, ValidationError
from rag_solution.repository.prompt_template_repository import PromptTemplateRepository
from rag_solution.schemas.prompt_template_schema import (
    PromptTemplateBase,
    PromptTemplateInput,
    PromptTemplateOutput,
    PromptTemplateType,
)


class PromptTemplateService:
    """Service for managing prompt templates.

    Provides CRUD operations for prompt templates including creation, retrieval,
    updates, and deletion. Handles different template types (RAG_QUERY, QUESTION_GENERATION)
    and manages user-specific template access.
    """

    def __init__(self: Any, db: Session) -> None:
        self.repository = PromptTemplateRepository(db)

    def create_template(self, template: PromptTemplateInput) -> PromptTemplateOutput:
        try:
            prompt_template = self.repository.create_template(template)
            from rag_solution.services.user_search_config_store import invalidate_user_search_config

            invalidate_user_search_config(prompt_template.user_id, self.repository.db)
            return PromptTemplateOutput.model_validate(prompt_template)
        except Exception as e:
            raise ValidationError(f"Failed to create template: {e!s}") from e

    def get_user_templates(self, user_id: UUID4) -> list[PromptTemplateOutput]:
        try:
            templates = self.repository.get_by_user_id(user_id)
            return [PromptTemplateOutput.model_validate(t) for t in templates]
        except Exception as e:
            raise ValidationError(f"Failed to retrieve templates: {e!s}") from e

    def get_by_type(self, user_id: UUID4, template_type: PromptTemplateType) -> PromptTemplateOutput | None:
        """Get single template by type and user ID.

        Args:
            template_type: Type of template to retrieve
            user_id: User UUID

        Returns:
            Optional[PromptTemplateOutput]: Template if found
        """
        try:
            templates = self.repository.get_by_user_id_and_type(user_id, template_type)
            if not templates:
                return None
            # Return the default template if exists, otherwise latest by creation date
            default_template = next((t for t in templates if t.is_default), None)
            if default_template:
                return PromptTemplateOutput.model_validate(default_template)
            # Get the latest template by creation date
            latest_template = max(templates, key=lambda t: t.created_at if t.created_at is not None else datetime.min)
            return PromptTemplateOutput.model_validate(latest_template)
        except Exception as e:
            raise ValidationError(f"Failed to retrieve template: {e!s}") from e

    def get_rag_template(self, user_id: UUID4) -> PromptTemplateOutput:
        """Get RAG query template for user.

        Args:
            user_id: User UUID

        Returns:
            PromptTemplateOutput: RAG template

        Raises:
            NotFoundError: If template not found
        """
        template = self.get_by_type(user_id, PromptTemplateType.RAG_QUERY)
        if not template:
            raise NotFoundError(
                resource_type="PromptTemplate",
                resource_id=f"RAG_QUERY:{user_id}",
                message="RAG query template not found",
            )
        return template

    def get_question_template(self, user_id: UUID4) -> PromptTemplateOutput:
        """Get question generation template for user.

        Args:
            user_id: User UUID

        Returns:
            PromptTemplateOutput: Question generation template

        Raises:
            NotFoundError: If template not found
        """
        template = self.get_by_type(user_id, PromptTemplateType.QUESTION_GENERATION)
        if not template:
            raise NotFoundError(
                resource_type="PromptTemplate",
                resource_id=f"QUESTION_GENERATION:{user_id}",
                message="Question generation template not found",
            )
        return template

    def get_evaluation_template(self, user_id: UUID4) -> PromptTemplateOutput | None:
        """Get evaluation template for user if it exists.

        Args:
            user_id: User UUID

        Returns:
            Optional[PromptTemplateOutput]: Evaluation template if found
        """
        return self.get_by_type(user_id, PromptTemplateType.RESPONSE_EVALUATION)

    def get_templates_by_type(self, user_id: UUID4, template_type: PromptTemplateType) -> list[PromptTemplateOutput]:
        try:
            templates = self.repository.get_by_user_id_and_type(user_id, template_type)
            return [PromptTemplateOutput.model_validate(t) for t in templates]
        except Exception as e:
            raise ValidationError(f"Failed to retrieve templates by type: {e!s}") from e

    def delete_template(self, user_id: UUID4, template_id: UUID4) -> bool:
        try:
            self.repository.delete_user_template(user_id, template_id)
            from rag_solution.services.user_search_config_store import invalidate_user_search_config

            invalidate_user_search_config(user_id, self.repository.db)
            return True
        except Exception as e:
            raise ValidationError(f"Failed to delete template: {e!s}") from e

    def update_template(self, template_id: UUID4, template_input: PromptTemplateInput) -> PromptTemplateOutput:
        """Update an existing prompt template.

        Args:
            template_id: UUID of the template to update
            template_input: Updated template data

        Returns:
            PromptTemplateOutput: Updated template

        Raises:
            ValidationError: If update fails
        """
        try:
            updated_template = self.repository.update(template_id, template_input.model_dump(exclude_unset=True))
            from rag_solution.services.user_search_config_store import invalidate_user_search_config

            invalidate_user_search_config(updated_template.user_id, self.repository.db)
            return PromptTemplateOutput.model_validate(updated_template)
        except Exception as e:
            raise ValidationError(f"Failed to update template: {e!s}") from e

    def set_default_template(self, template_id: UUID4) -> PromptTemplateOutput:
        """Set a template as the default for its type.

        Args:
            template_id: UUID of the template to set as default

        Returns:
            PromptTemplateOutput: Updated template

        Raises:
            ValidationError: If setting default fails
        """
        try:
            template = self.repository.get_by_id(template_id)
            if not template:
                raise NotFoundError(resource_type="PromptTemplate", resource_id=str(template_id))

            # Clear other defaults of the same type for this user
            other_templates = self.repository.get_by_user_id_and_type(template.user_id, template.template_type)
            for other_template in other_templates:
                if other_template.id != template_id and other_template.is_default:
                    self.repository.update(other_template.id, {"is_default": False})

            # Set this template as default
            updated_template = self.repository.update(template_id, {"is_default": True})
            from rag_solution.services.user_search_config_store import invalidate_user_search_config

            invalidate_user_search_config(updated_template.user_id, self.repository.db)
            return PromptTemplateOutput.model_validate(updated_template)
        except Exception as e:
            raise ValidationError(f"Failed to set default template: {e!s}") from e

    def format_prompt_by_id(self, template_id: UUID4, variables: dict[str, Any]) -> str:
        """Format a prompt using a template ID.

        Args:
            template_id: UUID4 of the template to use
            variables: Variables to substitute in the template

        Returns:
            Formatted prompt string

        Raises:
            PromptTemplateNotFoundError: If template not found
            ValidationError: If formatting fails
        """
        try:
            template = self.repository.get_by_id(template_id)
            if not template:
                raise PromptTemplateNotFoundError(template_id=str(template_id))

            return self._format_prompt_with_template(template, variables)
        except KeyError as e:
            raise ValidationError(f"Missing required variable: {e!s}") from e
        except Exception as e:
            raise ValidationError(f"Failed to format prompt: {e!s}") from e

    def format_prompt_with_template(self, template: PromptTemplateBase, variables: dict[str, Any]) -> str:
        """Format a prompt using a template object.

        Args:
            template: PromptTemplateBase object to use
            variables: Variables to substitute in the template

        Returns:
            Formatted prompt string

        Raises:
            ValidationError: If formatting fails
        """
        try:
            return self._format_prompt_with_template(template, variables)
        except KeyError as e:
            raise ValidationError(f"Missing required variable: {e!s}") from e
        except Exception as e:
            raise ValidationError(f"Failed to format prompt: {e!s}") from e

    def _format_prompt_with_template(self, template: PromptTemplateBase, variables: dict[str, Any]) -> str:
        """Internal method to format prompt with a template object.

        For RAG_QUERY templates, automatically appends Markdown formatting instructions
        to ensure well-structured, readable responses.

        Issue #655: Add explicit Markdown formatting requests to improve LLM output structure.
        """
        parts = []
        if template.system_prompt:
            parts.append(str(template.system_prompt))

        # Add Markdown formatting instructions for RAG_QUERY and COT_REASONING templates (Issue #655)
        if template.template_type in (PromptTemplateType.RAG_QUERY, PromptTemplateType.COT_REASONING):
            markdown_instructions = (
                "\n\nIMPORTANT - Response Formatting Requirements:\n"
                "Format your response in clean, well-structured Markdown:\n"
                "- Use ## for main sections and ### for subsections\n"
                "- Separate paragraphs with blank lines for better readability\n"
                "- Keep paragraphs concise (2-4 sentences maximum)\n"
                "- Use bullet points (-) for lists of items\n"
                "- Use numbered lists (1., 2., 3.) for sequential steps\n"
                "- Use **bold** for key concepts and important terms\n"
                "- Use *italic* for emphasis or definitions\n"
                "- Format tables using Markdown table syntax with | separators\n"
                "- Add blank lines before and after tables, lists, and code blocks\n"
                "\nExample structure:\n"
                "## Main Topic\n\n"
                "Brief introduction paragraph.\n\n"
                "### Key Points\n\n"
                "- First important point\n"
                "- Second important point\n\n"
                "Explanatory paragraph with **key terms** highlighted.\n\n"
                "---\n\n"
                "CRITICAL: Answer using ONLY the context provided below. "
                "Do NOT supplement with information from your training data. "
                "If the context does not contain sufficient information to fully answer "
                "the question, explicitly state what the context covers and what is missing.\n\n"
                "Now answer the following question using the provided context.\n"
                "Do NOT continue or complete the context text. Provide a direct answer."
            )
            parts.append(markdown_instructions)

        parts.append(template.template_format.format(**variables))
        return "\n\n".join(parts)

    # Legacy method for backward compatibility - will be deprecated
    def format_prompt(self, template_or_id: UUID4 | PromptTemplateBase, variables: dict[str, Any]) -> str:
        """Legacy method - use format_prompt_by_id or format_prompt_with_template instead."""
        try:
            if isinstance(template_or_id, uuid.UUID):
                return self.format_prompt_by_id(template_or_id, variables)
            else:
                return self.format_prompt_with_template(template_or_id, variables)
        except Exception as e:
            raise ValidationError(f"Failed to format prompt: {e!s}") from e

    def apply_context_strategy(self, template_id: UUID4, contexts: list[str]) -> str:
        """Apply context strategy to format contexts based on template settings."""
        template = self.repository.get_by_id(template_id)
        if not template:
            raise NotFoundError(resource_type="PromptTemplate", resource_id=str(template_id))

        if not template.context_strategy:
            return "\n\n".join(contexts)

        strategy = template.context_strategy
        max_chunks = strategy.get("max_chunks", len(contexts))
        separator: str = strategy.get("chunk_separator", "\n\n")
        strategy.get("ordering", "relevance")
        truncation: str = strategy.get("truncation", "end")

        selected_contexts = contexts[:max_chunks]
        formatted_contexts = []
        for chunk in selected_contexts:
            if template.max_context_length and len(chunk) > template.max_context_length:
                if truncation == "end":
                    chunk = chunk[: template.max_context_length]
                elif truncation == "start":
                    chunk = chunk[-template.max_context_length :]
                elif truncation == "middle":
                    half = template.max_context_length // 2
                    chunk = chunk[:half] + "..." + chunk[-half:]
            formatted_contexts.append(chunk)

        return separator.join(formatted_contexts)
