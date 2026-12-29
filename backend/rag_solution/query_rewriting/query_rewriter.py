import logging
from abc import ABC, abstractmethod
from typing import Any

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class QueryRewriterError(Exception):
    """Base exception class for QueryRewriter errors"""


class InvalidQueryError(QueryRewriterError):
    """Exception raised for invalid queries"""


class ConfigurationError(QueryRewriterError):
    """Exception raised for invalid configuration"""


class RewriterError(QueryRewriterError):
    """Exception raised when a specific rewriter fails"""


class BaseQueryRewriter(ABC):
    @abstractmethod
    def rewrite(self, query: str, context: dict[str, Any] | None = None) -> str:
        pass


class SimpleQueryRewriter(BaseQueryRewriter):
    def rewrite(self, query: str, context: dict[str, Any] | None = None) -> str:  # noqa: ARG002
        """Simple query rewriter that returns query unchanged.

        Generic boolean expansion like 'AND (relevant OR important OR key)' adds no value
        for semantic/vector search, as vector embeddings already capture semantic relevance.

        Args:
            query: The original search query
            context: Optional context (unused in simple rewriter)

        Returns:
            The original query unchanged
        """
        logger.info(f"Simple query rewriter: returning query unchanged: {query}")
        return query


class QueryRewriter:
    def __init__(self, config: dict[str, Any]) -> None:
        self.rewriters: list[BaseQueryRewriter] = []
        try:
            if not isinstance(config, dict):
                raise ConfigurationError("Config must be a dictionary")

            if config.get("use_simple_rewriter", True):
                self.rewriters.append(SimpleQueryRewriter())

            logger.info(f"Initialized QueryRewriter with {len(self.rewriters)} rewriters")
        except ConfigurationError as e:
            logger.error(f"Configuration error: {e!s}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error during QueryRewriter initialization: {e!s}")
            raise ConfigurationError(f"Failed to initialize QueryRewriter: {e!s}") from e

    def rewrite(self, query: str, context: dict[str, Any] | None = None) -> str:
        if not query or not query.strip():
            logger.error("Empty query provided")
            raise InvalidQueryError("Query cannot be empty")

        logger.info(f"Starting query rewriting process for: {query}")
        original_query = query
        for rewriter in self.rewriters:
            try:
                query = rewriter.rewrite(query, context)
            except RewriterError as e:
                logger.warning(f"Rewriter failed: {e!s}. Continuing with next rewriter.")
            except Exception as e:
                logger.error(f"Unexpected error in rewriter: {e!s}")
                # Fall back to the previous query state
                logger.info(f"Falling back to previous query state: {query}")

        if query == original_query:
            logger.warning("Query remained unchanged after rewriting process")
        else:
            logger.info(f"Final rewritten query: {query}")
        return query
