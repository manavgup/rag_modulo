"""Common dependencies for FastAPI routes.

This module provides reusable dependencies for authentication, authorization,
and service injection that can be used across all routers.
"""

import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from pydantic import UUID4
from sqlalchemy.orm import Session

from core.config import Settings, get_settings
from rag_solution.core.exceptions import NotFoundError
from rag_solution.file_management.database import get_db
from rag_solution.models.conversation import ConversationSession
from rag_solution.repository.conversation_repository import ConversationRepository
from rag_solution.schemas.search_schema import SearchInput
from rag_solution.schemas.user_schema import UserOutput
from rag_solution.services.agent_service import AgentService
from rag_solution.services.collection_service import CollectionService
from rag_solution.services.conversation_service import ConversationService
from rag_solution.services.conversation_summarization_service import ConversationSummarizationService
from rag_solution.services.file_management_service import FileManagementService
from rag_solution.services.llm_parameters_service import LLMParametersService
from rag_solution.services.llm_provider_service import LLMProviderService
from rag_solution.services.message_processing_orchestrator import MessageProcessingOrchestrator
from rag_solution.services.pipeline_service import PipelineService
from rag_solution.services.podcast_service import PodcastService
from rag_solution.services.prompt_template_service import PromptTemplateService
from rag_solution.services.question_service import QuestionService
from rag_solution.services.search_service import SearchService
from rag_solution.services.team_service import TeamService
from rag_solution.services.user_collection_service import UserCollectionService
from rag_solution.services.user_service import UserService
from rag_solution.services.user_team_service import UserTeamService
from rag_solution.services.voice_service import VoiceService

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: UUID4


def get_current_user(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> dict[Any, Any]:
    """Extract current user from request state.

    This assumes authentication middleware has already validated the user
    and added user info to request.state.

    In development mode with SKIP_AUTH=true, returns a mock user.
    Returns user_id as UUID object for consistency with database models.
    """
    # Check if authentication is skipped (development mode)
    if settings.skip_auth:
        # In bypass mode, user should be set by authentication middleware
        # This is a fallback that should rarely be used
        if hasattr(request.state, "user"):
            user_data = request.state.user.copy()  # Create copy to avoid mutating original

            # Apply the same user_id mapping logic as production mode
            if "user_id" not in user_data and "uuid" in user_data:
                user_data["user_id"] = (
                    UUID(user_data["uuid"]) if isinstance(user_data["uuid"], str) else user_data["uuid"]
                )
            elif isinstance(user_data.get("user_id"), str):
                user_data["user_id"] = UUID(user_data["user_id"])

            return user_data

        # Final fallback - should not happen in normal flow
        logger.warning("SKIP_AUTH=true but no user in request.state - using fallback")
        from core.identity_service import IdentityService

        mock_uuid = str(IdentityService.get_mock_user_id())
        return {
            "user_id": mock_uuid,
            "uuid": mock_uuid,
            "email": settings.mock_user_email,
            "name": settings.mock_user_name,
            "role": "admin",
        }

    # Production: require authentication
    if not hasattr(request.state, "user"):
        raise HTTPException(status_code=401, detail="Not authenticated")

    user_data = request.state.user.copy()  # Create copy to avoid mutating original

    # TODO: Standardize on single UUID field name (either 'user_id' or 'uuid') throughout codebase
    # Current dual-field pattern adds type conversion overhead and potential confusion
    # Tracked in follow-up issue for codebase-wide standardization

    # Ensure user_id is set as UUID object (some code expects it alongside uuid)
    if "user_id" not in user_data and "uuid" in user_data:
        # Convert string UUID to UUID object for consistency with database
        user_data["user_id"] = UUID(user_data["uuid"]) if isinstance(user_data["uuid"], str) else user_data["uuid"]
    elif isinstance(user_data.get("user_id"), str):
        user_data["user_id"] = UUID(user_data["user_id"])

    return user_data  # type: ignore[no-any-return]


def verify_user_access(
    user_id: UUID4, request: Request, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
) -> UserOutput:
    """Verify that the current user has access to the requested user resource.

    Args:
        user_id: The user ID being accessed
        request: The FastAPI request object
        db: Session
        settings: Application settings

    Returns:
        UserOutput object if access is granted

    Raises:
        HTTPException: 401 if not authenticated, 403 if not authorized
    """
    current_user = get_current_user(request, settings)

    # Check if user is accessing their own resources
    current_user_id = current_user.get("uuid")
    if current_user_id != str(user_id):
        # Could add admin check here if needed
        raise HTTPException(status_code=403, detail="Not authorized to access this user's resources")

    # Get and return the user object
    try:
        user_service = UserService(db, settings)
        return user_service.get_user_by_id(user_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


def verify_admin_access(
    request: Request, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
) -> UserOutput:
    """Verify that the current user has admin privileges.

    Args:
        request: The FastAPI request object
        db: Database session
        settings: Application settings

    Returns:
        Current user if admin

    Raises:
        HTTPException: 401 if not authenticated, 403 if not admin
    """
    current_user_data = get_current_user(request, settings)

    # Get the full user object to check role
    try:
        user_service = UserService(db, settings)
        user_id = UUID4(current_user_data.get("uuid"))
        current_user = user_service.get_user_by_id(user_id)
    except (ValueError, NotFoundError) as e:
        raise HTTPException(status_code=401, detail="Invalid user") from e

    # Check for admin role
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    return current_user


def verify_collection_access(
    collection_id: UUID4,
    user_id: UUID4,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> bool:
    """Verify that a user has access to a specific collection.

    Args:
        collection_id: The collection ID to check
        user_id: The user ID requesting access
        request: The FastAPI request object
        db: Database session
        settings: Application settings

    Returns:
        True if access is granted

    Raises:
        HTTPException: 401 if not authenticated, 403 if not authorized
    """
    current_user = get_current_user(request, settings)

    # Verify user is accessing their own resources
    current_user_id = current_user.get("uuid")
    if current_user_id != str(user_id):
        raise HTTPException(status_code=403, detail="Not authorized")

    # Check collection ownership (implement based on your business logic)
    user_collection_service = UserCollectionService(db)

    try:
        user_collections = user_collection_service.get_user_collections(user_id)
        if not any(uc.id == collection_id for uc in user_collections):
            raise HTTPException(status_code=403, detail="You don't have access to this collection")
    except NotFoundError:
        raise HTTPException(status_code=404, detail="Collection not found") from None

    return True


def verify_team_access(
    team_id: UUID4,
    user_id: UUID4,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> bool:
    """Verify that a user has access to a specific team.

    Args:
        team_id: The team ID to check
        user_id: The user ID requesting access
        request: The FastAPI request object
        db: Database session
        settings: Application settings

    Returns:
        True if access is granted

    Raises:
        HTTPException: 401 if not authenticated, 403 if not authorized
    """
    current_user = get_current_user(request, settings)

    # Verify user is accessing their own resources
    current_user_id = current_user.get("uuid")
    if current_user_id != str(user_id):
        raise HTTPException(status_code=403, detail="Not authorized")

    # Check team membership
    user_team_service = UserTeamService(db)

    try:
        user_teams = user_team_service.get_user_teams(user_id)
        if not any(ut.team_id == team_id for ut in user_teams):
            raise HTTPException(status_code=403, detail="You are not a member of this team")
    except NotFoundError:
        raise HTTPException(status_code=404, detail="Team not found") from None

    return True


# Service dependency factories
def get_user_service(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> UserService:
    """Get UserService instance."""
    return UserService(db, settings)


def get_collection_service(
    db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
) -> CollectionService:
    """Get CollectionService instance with proper dependency injection."""
    return CollectionService(db, settings)


async def require_authenticated_user(
    current_user: dict[Any, Any] = Depends(get_current_user),
) -> AuthenticatedUser:
    user_uuid = current_user.get("uuid")
    if not user_uuid:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return AuthenticatedUser(user_id=UUID(str(user_uuid)) if isinstance(user_uuid, str) else user_uuid)


def require_collection_ready(collection: Any, collection_id: UUID4) -> None:
    """SM-05: mirror legacy SearchService readiness gate (COMPLETED only)."""
    from rag_solution.schemas.collection_schema import CollectionStatus

    status = getattr(collection, "status", None)
    if status == CollectionStatus.COMPLETED or status == CollectionStatus.COMPLETED.value:
        return
    if status == CollectionStatus.PROCESSING or status == CollectionStatus.PROCESSING.value:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Collection {collection_id} is still processing documents. Please wait for processing to complete."
            ),
        )
    if status == CollectionStatus.CREATED or status == CollectionStatus.CREATED.value:
        raise HTTPException(
            status_code=400,
            detail=f"Collection {collection_id} has no documents. Please upload documents before searching.",
        )
    if status == CollectionStatus.ERROR or status == CollectionStatus.ERROR.value:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Collection {collection_id} encountered errors during processing. Please check collection status."
            ),
        )
    raise HTTPException(
        status_code=400,
        detail=f"Collection {collection_id} is not ready for search (status: {status}).",
    )


async def require_owned_session(
    session_id: UUID4,
    user: AuthenticatedUser = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
    collection_service: CollectionService = Depends(get_collection_service),
) -> ConversationSession:
    session = ConversationRepository(db).get_session_for_user(session_id, user.user_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    if not collection_service.user_can_query(user.user_id, session.collection_id):
        raise HTTPException(status_code=403, detail="No access to collection")
    return session


async def require_collection_access_for_search(
    search_input: SearchInput,
    user: AuthenticatedUser = Depends(require_authenticated_user),
    collection_service: CollectionService = Depends(get_collection_service),
) -> UUID4:
    collection = collection_service.get_collection(search_input.collection_id)
    if not collection:
        raise HTTPException(status_code=404, detail="Collection not found")
    if not collection_service.user_can_query(user.user_id, search_input.collection_id):
        raise HTTPException(status_code=403, detail="No access to collection")
    require_collection_ready(collection, search_input.collection_id)
    return search_input.collection_id


def get_file_service(
    db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
) -> FileManagementService:
    """Get FileManagementService instance with proper dependency injection."""
    return FileManagementService(db, settings)


def get_team_service(db: Session = Depends(get_db)) -> TeamService:
    """Get TeamService instance."""
    return TeamService(db)


def get_pipeline_service(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> PipelineService:
    """Get PipelineService instance with shared dependencies."""
    return PipelineService(
        db,
        settings,
        llm_provider_service=LLMProviderService(db),
        prompt_template_service=PromptTemplateService(db),
        llm_parameters_service=LLMParametersService(db, settings),
    )


def get_llm_provider_service(
    db: Session = Depends(get_db), _settings: Settings = Depends(get_settings)
) -> LLMProviderService:
    """Get LLMProviderService instance."""
    return LLMProviderService(db)


def get_question_service(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> QuestionService:
    """Get QuestionService instance with proper dependency injection."""
    return QuestionService(db, settings)


def get_search_service(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> SearchService:
    """Get SearchService instance with proper dependency injection."""
    return SearchService(db, settings)


def get_search_pipeline(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> "SearchPipeline":
    from rag_solution.search.pipeline import SearchPipeline

    search_service = SearchService(db, settings)
    return SearchPipeline(
        settings=settings,
        pipeline_service=search_service.pipeline_service,
        search_service=search_service,
    )


def get_llm_parameters_service(
    db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
) -> LLMParametersService:
    """Get LLMParametersService instance with proper dependency injection."""
    return LLMParametersService(db, settings)


def get_conversation_service(db: Session = Depends(get_db)) -> ConversationService:
    """Get ConversationService instance.

    Args:
        db: Database session dependency

    Returns:
        ConversationService instance
    """
    from rag_solution.repository.conversation_repository import ConversationRepository

    settings = get_settings()
    repository = ConversationRepository(db)
    question_service = QuestionService(db, settings)

    return ConversationService(db, settings, repository, question_service)


def get_conversation_repository(db: Session = Depends(get_db)) -> "ConversationRepository":
    """Get ConversationRepository instance.

    Args:
        db: Database session dependency

    Returns:
        ConversationRepository instance
    """
    from rag_solution.repository.conversation_repository import ConversationRepository

    return ConversationRepository(db)


def get_message_processing_orchestrator(
    db: Session = Depends(get_db),
) -> MessageProcessingOrchestrator:
    """Get MessageProcessingOrchestrator instance with all dependencies.

    This factory method creates a MessageProcessingOrchestrator with all required
    services, following dependency injection best practices.

    Args:
        db: Database session dependency

    Returns:
        MessageProcessingOrchestrator: Orchestrator for processing user messages
    """
    from rag_solution.generation.providers.factory import LLMProviderFactory
    from rag_solution.repository.conversation_repository import ConversationRepository
    from rag_solution.services.chain_of_thought_service import ChainOfThoughtService
    from rag_solution.services.conversation_context_service import ConversationContextService
    from rag_solution.services.entity_extraction_service import EntityExtractionService
    from rag_solution.services.llm_model_service import LLMModelService
    from rag_solution.services.token_tracking_service import TokenTrackingService

    settings = get_settings()

    # Create repository layer
    repository = ConversationRepository(db)

    # Shared leaf services — created ONCE, injected into all consumers
    llm_provider_service = LLMProviderService(db)
    prompt_template_service = PromptTemplateService(db)
    llm_parameters_service = LLMParametersService(db, settings)
    llm_provider_factory = LLMProviderFactory(db, settings)
    llm_model_service = LLMModelService(db)

    # Composed services — receive shared leaves (no internal re-creation)
    token_tracking_service = TokenTrackingService(db, settings, llm_model_service=llm_model_service)
    pipeline_service = PipelineService(
        db,
        settings,
        llm_provider_service=llm_provider_service,
        prompt_template_service=prompt_template_service,
        llm_parameters_service=llm_parameters_service,
    )
    search_service = SearchService(
        db,
        settings,
        llm_provider_service=llm_provider_service,
        llm_provider_factory=llm_provider_factory,
        pipeline_service=pipeline_service,
    )
    entity_extraction_service = EntityExtractionService(db, settings, provider_factory=llm_provider_factory)
    context_service = ConversationContextService(db, settings, entity_extraction_service)

    # Create CoT service (optional)
    cot_service = None
    try:
        provider = llm_provider_service.get_default_provider()
        if provider and hasattr(provider, "llm_base"):
            cot_service = ChainOfThoughtService(
                settings,
                provider.llm_base,
                search_service,
                db,
                llm_provider_service=llm_provider_service,
                prompt_template_service=prompt_template_service,
                token_tracking_service=token_tracking_service,
            )
    except Exception as e:
        # CoT is optional, continue without it
        logger.warning("Failed to initialize Chain of Thought service: %s", str(e))

    return MessageProcessingOrchestrator(
        db=db,
        settings=settings,
        conversation_repository=repository,
        search_service=search_service,
        context_service=context_service,
        token_tracking_service=token_tracking_service,
        llm_provider_service=llm_provider_service,
        chain_of_thought_service=cot_service,
    )


def get_conversation_summarization_service(db: Session = Depends(get_db)) -> ConversationSummarizationService:
    """Get ConversationSummarizationService instance.

    Args:
        db: Database session dependency

    Returns:
        ConversationSummarizationService instance
    """
    settings = get_settings()
    return ConversationSummarizationService(db, settings)


def get_agent_service(db: Session = Depends(get_db)) -> AgentService:
    """Get AgentService instance.

    Args:
        db: Database session dependency

    Returns:
        AgentService instance
    """
    return AgentService(db)


def get_prompt_template_service(db: Session = Depends(get_db)) -> PromptTemplateService:
    """Get PromptTemplateService instance.

    Args:
        db: Database session dependency

    Returns:
        PromptTemplateService instance
    """
    return PromptTemplateService(db)


def get_user_team_service(db: Session = Depends(get_db)) -> UserTeamService:
    """Get UserTeamService instance.

    Args:
        db: Database session dependency

    Returns:
        UserTeamService instance
    """
    return UserTeamService(db)


def get_podcast_service(
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PodcastService:
    """Get PodcastService instance with dependencies.

    Args:
        session: Database session
        settings: Application settings

    Returns:
        Configured PodcastService
    """
    collection_service = CollectionService(session, settings)
    search_service = SearchService(session, settings)

    return PodcastService(
        session=session,
        collection_service=collection_service,
        search_service=search_service,
    )


def get_voice_service(
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> VoiceService:
    """Get VoiceService instance with dependencies.

    Args:
        session: Database session
        settings: Application settings

    Returns:
        Configured VoiceService
    """
    return VoiceService(session=session, settings=settings)
