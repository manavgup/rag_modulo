"""Document ingestion pipeline.

This module provides functionality for ingesting documents from various sources
and storing them in vector databases for retrieval.
"""

import asyncio
import logging
import multiprocessing
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from core.config import Settings, get_settings
from core.custom_exceptions import DocumentStorageError
from core.identity_service import IdentityService
from rag_solution.data_ingestion.document_processor import DocumentProcessor
from rag_solution.data_ingestion.ingestion_timing import (
    STAGE_DOCLING_CONVERT,
    STAGE_EMBEDDING,
    STAGE_VECTOR_STORE,
    IngestionTimingBatch,
    allocate_proportional,
    allocate_proportional_int,
    apply_parse_timing,
    attach_timing_to_documents,
    chunk_counts_for_document_ids,
    finalize_totals,
    log_file_timing,
    page_count_for_document,
    parse_stages_from_document,
)
from vectordbs.data_types import Document
from vectordbs.utils.embeddings import get_embeddings_for_vector_store, plan_embedding_request_stats
from vectordbs.vector_store import VectorStore

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Remove module-level constants - use dependency injection instead
MAX_RETRIES = 3  # Maximum number of retries for storing a document


def resolve_ingestion_file_concurrency(settings: Settings, file_count: int) -> int:
    """Return the effective parse concurrency for a file batch.

    Defaults to 1 (sequential). Caps at the number of files so idle workers are
    not created. Invalid values fall back to 1 for fail-closed behavior when
    settings are mocked without the validator.
    """
    configured = getattr(settings, "ingestion_file_concurrency", 1)
    try:
        concurrency = int(configured)
    except (TypeError, ValueError):
        return 1
    if concurrency < 1:
        return 1
    if file_count < 1:
        return 1
    return min(concurrency, file_count)


def _collect_documents_sync(settings: Settings, file_path: str, document_id: str) -> list[Document]:
    """Parse one file in a worker thread with an isolated DocumentProcessor.

    Docling's DocumentConverter is not assumed thread-safe, so each concurrent
    file gets its own processor/converter rather than sharing one instance.
    """

    async def _collect(manager: Any, processor: DocumentProcessor) -> list[Document]:
        documents: list[Document] = []
        parse_started = time.perf_counter()
        async for document in processor.process_document(file_path, document_id):
            documents.append(document)
        parse_wall_seconds = time.perf_counter() - parse_started
        for document in documents:
            base = dict(document.ingestion_timing or {})
            base["_parse_wall_seconds"] = parse_wall_seconds
            document.ingestion_timing = base
        return documents

    with multiprocessing.Manager() as manager:
        processor = DocumentProcessor(manager, settings)
        return asyncio.run(_collect(manager, processor))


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
        self.last_ingestion_timings: list[dict[str, Any]] = []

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

    def _record_parse_results(
        self,
        batch: IngestionTimingBatch,
        _file_path: str,
        document_id: str,
        documents: list[Document],
        parse_wall_seconds: float,
    ) -> None:
        report = batch.reports.get(document_id)
        if report is None:
            return
        parse_stages = None
        for document in documents:
            if document.document_id == document_id:
                parse_stages = parse_stages_from_document(document)
                if parse_stages is not None:
                    break
        apply_parse_timing(report, parse_wall_seconds, parse_stages)
        report.chunk_count = chunk_counts_for_document_ids(documents, [document_id])[document_id]
        report.page_count = page_count_for_document(documents, document_id)

    async def load_documents(self, data_source: list[str], document_ids: list[str] | None = None) -> list[Document]:
        """Load documents from the specified data source and ingest them into the vector store."""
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

    async def _process_files(
        self, file_paths: list[str], document_ids: list[str], batch: IngestionTimingBatch
    ) -> list[Document]:
        """Parse files sequentially or with a bounded thread pool.

        When concurrency is 1, retain the legacy single-processor sequential path.
        When concurrency is greater than 1, each file runs in its own worker with an
        isolated DocumentProcessor so Docling converters are never shared across threads.
        Output order matches ``file_paths`` so document_id alignment stays stable.
        """
        concurrency = resolve_ingestion_file_concurrency(self.settings, len(file_paths))
        if len(document_ids) != len(file_paths):
            raise ValueError(
                f"document_ids length ({len(document_ids)}) must match file_paths length ({len(file_paths)})"
            )
        resolved_ids = document_ids

        if concurrency == 1:
            processed_documents: list[Document] = []
            with multiprocessing.Manager() as manager:
                processor = DocumentProcessor(manager, self.settings)
                for file_path, document_id in zip(file_paths, resolved_ids, strict=True):
                    logger.info("Processing file: %s", file_path)
                    logger.info("Using document_id: %s for file: %s", document_id, file_path)
                    file_docs: list[Document] = []
                    parse_started = time.perf_counter()
                    try:
                        async for document in processor.process_document(file_path, document_id):
                            file_docs.append(document)
                            processed_documents.append(document)
                    except Exception as e:
                        batch.mark_failed(document_id, STAGE_DOCLING_CONVERT, str(e))
                        logger.error("Error processing file %s: %s", file_path, e, exc_info=True)
                        raise
                    self._record_parse_results(
                        batch, file_path, document_id, file_docs, time.perf_counter() - parse_started
                    )
            return processed_documents

        logger.info(
            "Processing %d files with ingestion_file_concurrency=%d",
            len(file_paths),
            concurrency,
        )
        loop = asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            tasks = [
                loop.run_in_executor(
                    executor,
                    _collect_documents_sync,
                    self.settings,
                    file_path,
                    document_id,
                )
                for file_path, document_id in zip(file_paths, resolved_ids, strict=True)
            ]
            per_file_results = await asyncio.gather(*tasks, return_exceptions=True)

        processed_documents = []
        first_error: BaseException | None = None
        for file_path, document_id, outcome in zip(file_paths, resolved_ids, per_file_results, strict=True):
            if isinstance(outcome, BaseException):
                batch.mark_failed(document_id, STAGE_DOCLING_CONVERT, str(outcome))
                if first_error is None:
                    first_error = outcome
                continue
            documents = outcome
            processed_documents.extend(documents)
            parse_wall = 0.0
            for doc in documents:
                if doc.document_id == document_id and isinstance(doc.ingestion_timing, dict):
                    parse_wall = float(doc.ingestion_timing.get("_parse_wall_seconds", 0.0))
                    break
            self._record_parse_results(batch, file_path, document_id, documents, parse_wall)
        if first_error is not None:
            logger.error("Error during concurrent document processing: %s", first_error, exc_info=True)
            raise first_error
        return processed_documents

    async def ingest_documents(self, file_paths: list[str], document_ids: list[str] | None = None) -> list[Document]:
        """Ingest documents and store them in the vector store.

        Args:
            file_paths: List of file paths to process
            document_ids: Optional list of document IDs to use (must match file_paths length)
        """
        # Validate document_ids if provided
        if document_ids is not None and len(document_ids) != len(file_paths):
            raise ValueError(
                f"document_ids length ({len(document_ids)}) must match file_paths length ({len(file_paths)})"
            )

        resolved_ids = [
            document_ids[i] if document_ids else IdentityService.generate_document_id() for i in range(len(file_paths))
        ]
        timing_batch = IngestionTimingBatch()
        for file_path, document_id in zip(file_paths, resolved_ids, strict=True):
            timing_batch.register_file(file_path, document_id)

        processed_documents: list[Document] = []
        try:
            processed_documents = await self._process_files(file_paths, resolved_ids, timing_batch)
        except Exception:
            self._finalize_timing_batch(processed_documents, timing_batch, resolved_ids)
            raise

        if processed_documents:
            all_texts = [chunk.text for doc in processed_documents for chunk in doc.chunks]
            request_count, batch_size = plan_embedding_request_stats(all_texts, self.settings)
            ordered_reports = [
                timing_batch.reports[doc_id] for doc_id in resolved_ids if doc_id in timing_batch.reports
            ]
            weights = [report.chunk_count for report in ordered_reports]
            request_shares = allocate_proportional_int(request_count, weights)
            for report, share in zip(ordered_reports, request_shares, strict=True):
                report.embedding_request_count = share
                report.embedding_request_count_batch_total = request_count
                report.embedding_batch_size = batch_size

            logger.info("Generating embeddings for %d documents", len(processed_documents))
            embed_started = time.perf_counter()

            def _embed() -> list[Document]:
                return self._embed_documents_batch(processed_documents)

            try:
                processed_documents = await asyncio.to_thread(_embed)
            except Exception as exc:
                for document_id in resolved_ids:
                    report = timing_batch.reports.get(document_id)
                    if report and report.failed_stage is None:
                        timing_batch.mark_failed(document_id, STAGE_EMBEDDING, str(exc))
                self._finalize_timing_batch(processed_documents, timing_batch, resolved_ids)
                raise

            embed_seconds = time.perf_counter() - embed_started

            store_started = time.perf_counter()

            def _store() -> None:
                self.store_documents_in_vector_store(processed_documents)

            try:
                await asyncio.to_thread(_store)
            except Exception as exc:
                for document_id in resolved_ids:
                    report = timing_batch.reports.get(document_id)
                    if report and report.failed_stage is None:
                        timing_batch.mark_failed(document_id, STAGE_VECTOR_STORE, str(exc))
                self._finalize_timing_batch(processed_documents, timing_batch, resolved_ids)
                raise

            store_seconds = time.perf_counter() - store_started

            weights = [report.chunk_count for report in ordered_reports]
            for report, share in zip(ordered_reports, allocate_proportional(embed_seconds, weights), strict=True):
                report.embedding_seconds = share
            for report, share in zip(ordered_reports, allocate_proportional(store_seconds, weights), strict=True):
                report.vector_store_insert_seconds = share

        self._finalize_timing_batch(processed_documents, timing_batch, resolved_ids)
        return processed_documents

    def _finalize_timing_batch(
        self,
        processed_documents: list[Document],
        timing_batch: IngestionTimingBatch,
        resolved_ids: list[str],
    ) -> None:
        ordered_reports = [timing_batch.reports[doc_id] for doc_id in resolved_ids if doc_id in timing_batch.reports]
        finalize_totals(ordered_reports)
        attach_timing_to_documents(processed_documents, timing_batch.reports)
        self.last_ingestion_timings = [report.to_metadata_dict() for report in ordered_reports]
        for report in ordered_reports:
            log_file_timing(report)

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
