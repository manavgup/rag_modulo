from typing import Any

from rag_solution.data_ingestion.ingestion import DocumentStore

from .retriever import BaseRetriever, VectorRetriever


class RetrieverFactory:
    @staticmethod
    def create_retriever(config: dict[str, Any], document_store: DocumentStore) -> BaseRetriever:
        """
        Create and return a retriever based on the given configuration.

        Args:
            config (Dict[str, Any]): Configuration for the retriever.
            document_store (DocumentStore): The document store to use for retrieval.

        Returns:
            BaseRetriever: An instance of a retriever.

        Raises:
            ValueError: If an invalid retriever type is specified in the configuration.
        """
        retriever_type = config.get("type", "vector")

        if retriever_type == "vector":
            return VectorRetriever(document_store)

        raise ValueError(f"Invalid retriever type: {retriever_type}. Only 'vector' is supported.")
