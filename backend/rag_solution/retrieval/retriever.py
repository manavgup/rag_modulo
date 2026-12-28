import logging
from abc import ABC, abstractmethod
from typing import Any

from rag_solution.data_ingestion.ingestion import DocumentStore
from vectordbs.data_types import Document, DocumentChunk, QueryResult, VectorQuery

logger = logging.getLogger(__name__)


class BaseRetriever(ABC):
    @abstractmethod
    def retrieve(self, collection_name: str, query: VectorQuery) -> list[QueryResult]:
        """
        Retrieve relevant documents based on the query.

        Args:
            collection_name (str): The name of the collection to retrieve from.
            query (VectorQuery): The query object containing search parameters.

        Returns:
            List[QueryResult]: A list of retrieved documents with their relevance scores.
        """


class VectorRetriever(BaseRetriever):
    def __init__(self: Any, document_store: DocumentStore) -> None:
        """
        Initialize the VectorRetriever. In our implementation this just calls the vector database.

        Args:
            document_store (DocumentStore): The document store to use for retrieval.
        """
        self.document_store = document_store

    def retrieve(self, collection_name: str, query: VectorQuery) -> list[QueryResult]:
        """
        Retrieve relevant documents based on the query using vector similarity.

        Args:
            collection_name (str): The name of the collection to retrieve from.
            query (VectorQuery): The query object containing search parameters.

        Returns:
            List[QueryResult]: A list of retrieved documents with their relevance scores.
        """
        try:
            # DEBUG: Log query before vector store call
            logger.debug(
                "VectorRetriever.retrieve: query='%s...', collection=%s, n=%d",
                query.text[:50] if len(query.text) > 50 else query.text,
                collection_name,
                query.number_of_results,
            )

            results: list[QueryResult] = self.document_store.vector_store.retrieve_documents(
                query.text, collection_name, query.number_of_results
            )
            logger.info(f"Received {len(results)} documents for query: {query.text}")

            # DEBUG: Log first result
            if results:
                first = results[0]
                logger.info("  First result in VectorRetriever: score=%.4f", first.score)

            return results
        except ValueError as e:
            logger.warning(f"Vector retrieval failed: {e}")
            return []


# Example usage
if __name__ == "__main__":
    from vectordbs.factory import get_datastore

    from .factories import RetrieverFactory

    # Initialize vector store and documents
    vector_store = get_datastore("milvus")  # Or any other supported vector store
    document_store = DocumentStore(vector_store, "test_collection")
    config = {"type": "vector"}
    retriever = RetrieverFactory.create_retriever(config, document_store)

    # Simulate document ingestion
    documents = [
        Document(
            name="relativity",
            document_id="1",
            chunks=[DocumentChunk(chunk_id="1_1", text="The theory of relativity was developed by Albert Einstein.")],
        ),
        Document(
            name="quantum",
            document_id="2",
            chunks=[
                DocumentChunk(
                    chunk_id="2_1",
                    text="Quantum mechanics describes the behavior of matter and energy at the atomic scale.",
                )
            ],
        ),
        Document(
            name="bigbang",
            document_id="3",
            chunks=[DocumentChunk(chunk_id="3_1", text="The Big Bang theory explains the origin of the universe.")],
        ),
    ]
    # Note: DocumentStore doesn't have add_documents method in this implementation
    # This is just example code

    # Create a vector query
    query = VectorQuery(text="Who developed the theory of relativity?", number_of_results=2)
    results = retriever.retrieve("test_collection", query)

    for result in results:
        print(f"ID: {result.chunk.chunk_id}, Score: {result.score}, Content: {result.chunk.text[:100]}...")
