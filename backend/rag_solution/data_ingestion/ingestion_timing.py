"""Per-file ingestion stage timing helpers (#928)."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

LOG_PREFIX = "ingestion_file_timing"

STAGE_DOCLING_CONVERT = "docling_convert"
STAGE_CHUNKING = "chunking"
STAGE_EMBEDDING = "embedding"
STAGE_VECTOR_STORE = "vector_store_insert"

EMBEDDING_REQUEST_COUNT_NOTE = "Per-file share of batch embedding HTTP requests, allocated by chunk count"
EMBEDDING_REQUEST_BATCH_TOTAL_NOTE = "Total embedding HTTP requests for the entire ingest_documents call"


@dataclass
class ParseStageTiming:
    """Parse/chunk sub-stage seconds captured in the document processor."""

    docling_convert_seconds: float = 0.0
    chunking_seconds: float = 0.0

    def as_dict(self) -> dict[str, float]:
        return {
            "docling_convert_seconds": round(self.docling_convert_seconds, 3),
            "chunking_seconds": round(self.chunking_seconds, 3),
        }


@dataclass
class FileIngestionTiming:
    """Timing report for one input file / document_id."""

    file_path: str
    document_id: str
    filename: str
    docling_convert_seconds: float = 0.0
    chunking_seconds: float = 0.0
    embedding_seconds: float = 0.0
    vector_store_insert_seconds: float = 0.0
    total_seconds: float = 0.0
    page_count: int | None = None
    chunk_count: int = 0
    embedding_request_count: int | None = None
    embedding_request_count_batch_total: int | None = None
    embedding_batch_size: int | None = None
    failed_stage: str | None = None
    error: str | None = None

    def to_metadata_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "file_path": self.file_path,
            "document_id": self.document_id,
            "filename": self.filename,
            "docling_convert_seconds": round(self.docling_convert_seconds, 3),
            "chunking_seconds": round(self.chunking_seconds, 3),
            "embedding_seconds": round(self.embedding_seconds, 3),
            "vector_store_insert_seconds": round(self.vector_store_insert_seconds, 3),
            "total_seconds": round(self.total_seconds, 3),
            "chunk_count": self.chunk_count,
        }
        if self.page_count is not None:
            payload["page_count"] = self.page_count
        if self.embedding_request_count is not None:
            payload["embedding_request_count"] = self.embedding_request_count
        if self.embedding_request_count_batch_total is not None:
            payload["embedding_request_count_batch_total"] = self.embedding_request_count_batch_total
        if self.embedding_batch_size is not None:
            payload["embedding_batch_size"] = self.embedding_batch_size
        if self.embedding_request_count_batch_total is not None:
            payload["embedding_request_count_note"] = EMBEDDING_REQUEST_COUNT_NOTE
            payload["embedding_request_count_batch_total_note"] = EMBEDDING_REQUEST_BATCH_TOTAL_NOTE
        if self.embedding_seconds or self.vector_store_insert_seconds:
            payload["embedding_seconds_note"] = "Allocated share of batch embed wall time by chunk count"
            payload["vector_store_insert_seconds_note"] = (
                "Allocated share of batch vector-store insert wall time by chunk count"
            )
        if self.failed_stage is not None:
            payload["failed_stage"] = self.failed_stage
        if self.error is not None:
            payload["error"] = self.error
        return payload


@dataclass
class IngestionTimingBatch:
    """Tracks per-file reports for one ingest_documents call."""

    reports: dict[str, FileIngestionTiming] = field(default_factory=dict)

    def register_file(self, file_path: str, document_id: str) -> FileIngestionTiming:
        import os

        report = FileIngestionTiming(
            file_path=file_path,
            document_id=document_id,
            filename=os.path.basename(file_path),
        )
        self.reports[document_id] = report
        return report

    def mark_failed(self, document_id: str, stage: str, error: str) -> None:
        report = self.reports.get(document_id)
        if report is None:
            return
        report.failed_stage = stage
        report.error = error[:500]


def allocate_proportional_int(total: int, weights: list[int]) -> list[int]:
    """Split a non-negative integer across files by chunk weights; parts sum to *total*."""
    if total <= 0 or not weights:
        return [0 for _ in weights]
    weight_sum = sum(weights)
    if weight_sum <= 0:
        return [0 for _ in weights]
    raw = [total * weight / weight_sum for weight in weights]
    floors = [int(part) for part in raw]
    remainder = total - sum(floors)
    if remainder > 0:
        order = sorted(range(len(weights)), key=lambda index: raw[index] - floors[index], reverse=True)
        for index in order[:remainder]:
            floors[index] += 1
    return floors


def allocate_proportional(total_seconds: float, weights: list[int]) -> list[float]:
    """Split batch wall time across files by chunk counts."""
    if not weights:
        return []
    weight_sum = sum(weights)
    if weight_sum <= 0:
        return [0.0 for _ in weights]
    return [total_seconds * weight / weight_sum for weight in weights]


def chunk_counts_for_document_ids(documents: list[Any], document_ids: list[str]) -> dict[str, int]:
    """Sum chunk counts per document_id from processed Document objects."""
    counts = dict.fromkeys(document_ids, 0)
    for document in documents:
        doc_id = getattr(document, "document_id", None)
        if doc_id in counts:
            counts[doc_id] += len(getattr(document, "chunks", []) or [])
    return counts


def page_count_for_document(documents: list[Any], document_id: str) -> int | None:
    for document in documents:
        if getattr(document, "document_id", None) != document_id:
            continue
        timing_page_count = _parse_page_count_from_timing(getattr(document, "ingestion_timing", None))
        if timing_page_count is not None:
            return timing_page_count
        metadata = getattr(document, "metadata", None)
        total_pages = getattr(metadata, "total_pages", None) if metadata is not None else None
        if isinstance(total_pages, int):
            return total_pages
    return None


def _parse_page_count_from_timing(raw: Any) -> int | None:
    if not isinstance(raw, dict):
        return None
    page_count = raw.get("_parse_page_count")
    if isinstance(page_count, int) and page_count > 0:
        return page_count
    stages = raw.get("_parse_stages")
    if isinstance(stages, dict):
        staged = stages.get("page_count")
        if isinstance(staged, int) and staged > 0:
            return staged
    return None


def parse_stages_from_document(document: Any) -> ParseStageTiming | None:
    raw = getattr(document, "ingestion_timing", None)
    if not isinstance(raw, dict):
        return None
    stages = raw.get("_parse_stages")
    if not isinstance(stages, dict):
        return None
    return ParseStageTiming(
        docling_convert_seconds=float(stages.get("docling_convert_seconds", 0.0)),
        chunking_seconds=float(stages.get("chunking_seconds", 0.0)),
    )


def apply_parse_timing(
    report: FileIngestionTiming,
    parse_wall_seconds: float,
    parse_stages: ParseStageTiming | None,
) -> None:
    """Merge processor sub-stages or attribute all parse wall time to convert."""
    if parse_stages is not None and (parse_stages.docling_convert_seconds or parse_stages.chunking_seconds):
        report.docling_convert_seconds = parse_stages.docling_convert_seconds
        report.chunking_seconds = parse_stages.chunking_seconds
    else:
        report.docling_convert_seconds = parse_wall_seconds
        report.chunking_seconds = 0.0


def finalize_totals(reports: list[FileIngestionTiming]) -> None:
    for report in reports:
        report.total_seconds = (
            report.docling_convert_seconds
            + report.chunking_seconds
            + report.embedding_seconds
            + report.vector_store_insert_seconds
        )


def log_file_timing(report: FileIngestionTiming) -> None:
    logger.info("%s %s", LOG_PREFIX, json.dumps(report.to_metadata_dict(), sort_keys=True))


def attach_timing_to_documents(documents: list[Any], reports: dict[str, FileIngestionTiming]) -> None:
    for document in documents:
        doc_id = getattr(document, "document_id", None)
        if doc_id in reports:
            document.ingestion_timing = reports[doc_id].to_metadata_dict()


def public_timing_row(report: FileIngestionTiming, cloud: str | None = None) -> dict[str, Any]:
    row = report.to_metadata_dict()
    if cloud:
        row["cloud"] = cloud
    return row
