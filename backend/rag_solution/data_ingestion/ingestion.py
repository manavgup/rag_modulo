"""Document ingestion pipeline.

This module provides functionality for ingesting documents from various sources
and storing them in vector databases for retrieval.
"""

import asyncio
import logging
import multiprocessing
from typing import Any

from core.config import Settings, get_settings
from core.custom_exceptions import DocumentStorageError
from core.identity_service import IdentityService
from rag_solution.data_ingestion.document_processor import DocumentProcessor
from vectordbs.data_types import Document
from vectordbs.utils.embeddings import get_embeddings_for_vector_store
from vectordbs.vector_store import VectorStore

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Remove module-level constants - use dependency injection instead
MAX_RETRIES = 3  # Maximum number of retries for storing a document


class DocumentStore:
    """Document store for managing document ingestion and storage.

    This class handles the complete pipeline from document processing
    to vector storage, providing a unified interface for document management.
    """

    def __init__(
        self: Any, vector_store: VectorStore, collection_name: str, settings: Settings = get_settings()
    ) -> None:
        """Initialize document store with dependency injection."""
        self.settings = settings
        self.vector_store = vector_store
        self.collection_name = collection_name
        self.documents: list[Document] = []

    def _embed_documents_batch(self, documents: list[Document]) -> list[Document]:
        """Embed all chunks from all documents in a single batch operation."""
        if not documents:
            return documents

        # Collect all text chunks from all documents
        all_texts = []
        chunk_mapping = []  # Track which chunk belongs to which document

        for doc_idx, document in enumerate(documents):
            for chunk_idx, chunk in enumerate(document.chunks):
                all_texts.append(chunk.text)
                chunk_mapping.append((doc_idx, chunk_idx))

        # Single embedding call for all texts
        if all_texts:
            logger.info("Generating embeddings for %d chunks across %d documents", len(all_texts), len(documents))
            try:
                # Reject incompatible indexes before spending an embedding call.
                self.vector_store.validate_embedding_profile(self.collection_name)
                # Indexing and search must share the same embedding provider and
                # deployment profile. Do not hard-code the generation provider.
                all_embeddings = get_embeddings_for_vector_store(all_texts, self.settings)

                logger.info("Received %d embeddings from provider", len(all_embeddings))

                if not all_embeddings:
                    logger.error("No embeddings returned from provider!")
                    raise ValueError("No embeddings returned from provider")

                if all_embeddings:
                    logger.info("First embedding length: %d", len(all_embeddings[0]) if all_embeddings[0] else 0)
                    logger.info("First embedding type: %s", type(all_embeddings[0]))

                # Assign embeddings back to chunks
                for embedding_idx, (doc_idx, chunk_idx) in enumerate(chunk_mapping):
                    if embedding_idx < len(all_embeddings):
                        if all_embeddings[embedding_idx]:
                            documents[doc_idx].chunks[chunk_idx].embeddings = all_embeddings[embedding_idx]
                            logger.debug(
                                "Assigned embedding %d to document %d chunk %d", embedding_idx, doc_idx, chunk_idx
                            )
                        else:
                            logger.error("Embedding %d is empty/None!", embedding_idx)
                            raise ValueError(f"Embedding {embedding_idx} is empty/None")
                    else:
                        logger.error("No embedding available for index %d", embedding_idx)
                        raise ValueError(f"No embedding available for index {embedding_idx}")

                logger.info("Successfully embedded %d chunks", len(all_texts))

            except Exception as e:
                logger.error("Error during embedding generation: %s", e, exc_info=True)
                raise ValueError(f"Embedding generation failed: {e}") from e

        return documents

    async def load_documents(self, data_source: list[str], document_ids: list[str] | None = None) -> list[Document]:
        """Load documents from the specified data source and ingest them into the vector store.

        Args:
            data_source: List of file paths to process
            document_ids: Optional list of document IDs to use (must match data_source length)
        """
        try:
            processed_documents = await self.ingest_documents(data_source, document_ids)
            self.documents.extend(processed_documents)
            logger.info(
                "Ingested and processed %d documents into collection: %s",
                len(processed_documents),
                self.collection_name,
            )
            return processed_documents
        except Exception as e:
            logger.error("Error ingesting documents: %s", e, exc_info=True)
            raise

    async def ingest_documents(self, file_paths: list[str], document_ids: list[str] | None = None) -> list[Document]:
        """Ingest documents and store them in the vector store.

        Args:
            file_paths: List of file paths to process
            document_ids: Optional list of document IDs to use (must match file_paths length)
        """
        processed_documents: list[Document] = []

        # Validate document_ids if provided
        if document_ids is not None and len(document_ids) != len(file_paths):
            raise ValueError(
                f"document_ids length ({len(document_ids)}) must match file_paths length ({len(file_paths)})"
            )

        # Phase 1: Process all documents (structure only, no embeddings)
        with multiprocessing.Manager() as manager:
            processor = DocumentProcessor(manager, self.settings)

            for i, file_path in enumerate(file_paths):
                logger.info("Processing file: %s", file_path)
                try:
                    # Use provided document_id or generate new one
                    document_id = document_ids[i] if document_ids else IdentityService.generate_document_id()
                    logger.info("Using document_id: %s for file: %s", document_id, file_path)

                    # Process the document (without embeddings)
                    documents_iterator = processor.process_document(file_path, document_id)
                    async for document in documents_iterator:
                        processed_documents.append(document)
                except Exception as e:
                    logger.error("Error processing file %s: %s", file_path, e, exc_info=True)
                    raise e

        # Phase 2/3: Embed + store off the event loop so status polling stays responsive (#868)
        if processed_documents:
            logger.info("Generating embeddings for %d documents", len(processed_documents))
            processed_documents = await asyncio.to_thread(self._embed_documents_batch, processed_documents)
            await asyncio.to_thread(self.store_documents_in_vector_store, processed_documents)

        return processed_documents

    def store_documents_in_vector_store(self, documents: list[Document]) -> None:
        """Store documents in the vector store."""
        try:
            logger.info("Storing documents in collection %s", self.collection_name)
            self.vector_store.add_documents(self.collection_name, documents)
            logger.info("Successfully stored documents in collection %s", self.collection_name)
        except Exception as e:
            logger.error("Error storing documents: %s", e, exc_info=True)
            raise DocumentStorageError(
                doc_id="", storage_path="", error_type="storage_failed", message=f"Error: {e}"
            ) from e

    def get_documents(self) -> list[Document]:
        """Get all documents in the document store."""
        return self.documents

    async def clear(self) -> None:
        """Clear all documents from the document store and vector store."""
        try:
            self.vector_store.delete_collection(self.collection_name)
            self.vector_store.create_collection(self.collection_name)
            self.documents.clear()
            logger.info("Cleared all documents from collection: %s", self.collection_name)
        except Exception as e:
            logger.error("Error clearing documents: %s", e, exc_info=True)
            raise
