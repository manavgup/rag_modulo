"""Search router for RAG Modulo API.

This module provides FastAPI router endpoints for search operations,
including RAG (Retrieval-Augmented Generation) queries that combine
document retrieval with LLM-based answer generation.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from rag_solution.core.dependencies import (
    AuthenticatedUser,
    get_search_pipeline,
    get_search_service,
    require_authenticated_user,
    require_collection_access_for_search,
)
from core.custom_exceptions import ValidationError
from rag_solution.schemas.search_schema import SearchInput, SearchOutput
from rag_solution.search.pipeline import SearchPipeline, build_pipeline_request_from_search_input
from rag_solution.services.search_service import SearchService

router = APIRouter(prefix="/api/search", tags=["search"])


@router.post(
    "",
    response_model=SearchOutput,
    summary="Question LLM in a scope of documents added to selected collection",
    description="Submit question to LLM providing a collection of documents as a context",
    responses={
        200: {"description": "LLM response generated successfully"},
        400: {"description": "Invalid input data"},
        401: {"description": "Unauthorized"},
        404: {"description": "Collection not found"},
        500: {"description": "Internal server error"},
    },
)
async def search(
    search_input: SearchInput,
    user: Annotated[AuthenticatedUser, Depends(require_authenticated_user)],
    collection_id: Annotated[UUID, Depends(require_collection_access_for_search)],
    pipeline: Annotated[SearchPipeline, Depends(get_search_pipeline)],
    search_service: Annotated[SearchService, Depends(get_search_service)],
) -> SearchOutput:
    """
    Process a search query through the RAG pipeline.

    SECURITY: Requires authentication. User ID is extracted from JWT token.

    Args:
        search_input (SearchInput): Input data containing question and collection ID
        current_user (dict): Authenticated user from JWT token
        search_service (SearchService): The search service instance from dependency injection

    Returns:
        SearchOutput: Contains the generated answer, source documents, and evaluation info

    Raises:
        HTTPException: With appropriate status code and error detail
    """
    try:
        search_input.user_id = user.user_id
        search_input.collection_id = collection_id
        search_service._validate_search_input(search_input)  # pylint: disable=protected-access

        config = search_input.config_metadata or {}
        if config.get("cot_enabled"):
            return await search_service.search(search_input)

        request, cfg = build_pipeline_request_from_search_input(search_input, pipeline.settings)
        response = await pipeline.run(request, cfg)
        return search_service.search_output_from_response(response)
    except HTTPException as he:
        raise he
    except ValidationError as ve:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(ve)) from ve
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(ve)) from ve
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Error processing search: {e!s}"
        ) from e
