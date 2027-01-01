"""Strict, deterministic golden RAG oracle; not a live RAG runner.

Use recorded upload IDs, never IDs inferred from a response. Page text in the
versioned corpus is the independent source of truth. This contract evaluates
the actual SearchOutput shape, not an LLM judge or a confidence threshold.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import pymupdf
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from rag_solution.schemas.structured_output_schema import StructuredAnswer

MANIFEST_PATH = Path(__file__).with_name("golden_rag_v1.json")


class GoldenVerificationError(AssertionError):
    """A missing or incorrect answer/evidence must fail the caller's test."""


def _require(condition: bool, message: str) -> None:
    # Do not use bare assert here: the gate must also work under python -O.
    if not condition:
        raise GoldenVerificationError(message)


def _normalize(value: str) -> str:
    """Allow whitespace differences only; do not change numbers, words or punctuation."""
    return " ".join(value.split())


class _FixtureModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class GoldenPage(_FixtureModel):
    number: int = Field(ge=1)
    text: str = Field(min_length=1)


class GoldenDocument(_FixtureModel):
    key: str = Field(min_length=1)
    title: str = Field(min_length=1)
    filename: str = Field(min_length=1)
    pages: list[GoldenPage] = Field(min_length=1)


class GoldenEvidence(_FixtureModel):
    document: str
    page_number: int = Field(ge=1)
    quote: str = Field(min_length=1)


class GoldenCase(_FixtureModel):
    id: str = Field(min_length=1)
    question: str = Field(min_length=1)
    kind: Literal["answerable", "unanswerable"]
    accepted_answers: list[str] = Field(min_length=1)
    evidence: list[GoldenEvidence]

    @model_validator(mode="after")
    def validate_case(self) -> GoldenCase:
        if (self.kind == "answerable") != bool(self.evidence):
            raise ValueError(f"{self.id}: only answerable cases must have source evidence")
        if any(not _normalize(answer) for answer in self.accepted_answers):
            raise ValueError(f"{self.id}: empty accepted answer")
        return self


class GoldenManifest(_FixtureModel):
    version: Literal[1]
    description: str
    documents: list[GoldenDocument] = Field(min_length=1)
    cases: list[GoldenCase] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_manifest(self) -> GoldenManifest:
        for key in ("key", "title", "filename"):
            if len({getattr(doc, key) for doc in self.documents}) != len(self.documents):
                raise ValueError(f"Duplicate corpus document {key}")
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("Duplicate golden case ID")
        if len({case.question for case in self.cases}) != len(self.cases):
            raise ValueError("Duplicate golden question")
        for doc in self.documents:
            if [page.number for page in doc.pages] != list(range(1, len(doc.pages) + 1)):
                raise ValueError(f"{doc.key}: page numbers must be consecutive and start at one")
            if any(not _normalize(page.text) for page in doc.pages):
                raise ValueError(f"{doc.key}: blank page")
        for case in self.cases:
            for item in case.evidence:
                page = self.page(item.document, item.page_number)
                if not _normalize(item.quote) or _normalize(item.quote) not in _normalize(page.text):
                    raise ValueError(f"{case.id}: evidence quote not present on declared source page")
            evidence_keys = {(item.document, item.page_number, item.quote) for item in case.evidence}
            if len(evidence_keys) != len(case.evidence):
                raise ValueError(f"{case.id}: duplicate evidence")
        return self

    def document(self, key: str) -> GoldenDocument:
        for doc in self.documents:
            if doc.key == key:
                return doc
        raise ValueError(f"Unknown corpus document {key!r}")

    def page(self, key: str, number: int) -> GoldenPage:
        for page in self.document(key).pages:
            if page.number == number:
                return page
        raise ValueError(f"{key}: unknown page {number}")


def load_manifest(path: Path = MANIFEST_PATH) -> GoldenManifest:
    """Load the versioned corpus and reject malformed or unverifiable fixtures."""
    return GoldenManifest.model_validate(json.loads(path.read_text(encoding="utf-8")))


def render_corpus(manifest: GoldenManifest) -> dict[str, bytes]:
    """Create deterministic upload-ready PDFs keyed by corpus document key.

    Each declared fixture page is a physical PDF page. Inventory rows remain
    literal pipe-delimited text; this does not certify table layout extraction.
    The caller uploads each result using the corresponding manifest filename.
    """
    corpus = {}
    for source in manifest.documents:
        with pymupdf.open() as pdf:
            pdf.set_metadata({"title": source.title})
            for expected_page in source.pages:
                page = pdf.new_page()
                rect = pymupdf.Rect(50, 50, page.rect.width - 50, page.rect.height - 50)
                remainder = page.insert_textbox(rect, expected_page.text, fontname="helv", fontsize=11)
                if remainder < 0:
                    raise ValueError(f"{source.key}: fixture page {expected_page.number} does not fit PDF")
            corpus[source.key] = pdf.tobytes(no_new_id=True, garbage=4, deflate=True)
    return corpus


def assert_golden_response(
    manifest: GoldenManifest,
    case: GoldenCase,
    response: dict[str, Any],
    document_ids: dict[str, UUID | str],
) -> None:
    """Assert exact short answer and independently corroborated source evidence.

    `document_ids` maps corpus keys to IDs returned by upload/ingestion (UUID4).
    Each positive citation must reference a retrieved chunk, an expected source
    page, and a contiguous excerpt containing the expected quote from that page.
    Every expected quote must be covered; unsupported or extra citations fail.
    Unanswerable cases require an explicit accepted abstention and no citations.
    The retrieved set may contain distractors, but none may support a false claim.
    """
    prefix = f"{case.id}: "
    _require(
        set(document_ids) == {doc.key for doc in manifest.documents},
        prefix + "document ID mapping must cover exactly the fixture uploads",
    )
    try:
        ids = {key: UUID(str(value)) for key, value in document_ids.items()}
    except (TypeError, ValueError) as exc:
        raise GoldenVerificationError(prefix + "invalid document ID mapping") from exc
    _require(
        all(value.version == 4 for value in ids.values()) and len(set(ids.values())) == len(ids),
        prefix + "expected distinct UUID4 upload IDs",
    )

    answer = response.get("answer")
    if not isinstance(answer, str):
        raise GoldenVerificationError(prefix + "missing answer text")
    raw_structured = response.get("structured_answer")
    if not isinstance(raw_structured, dict):
        raise GoldenVerificationError(prefix + "missing structured answer")
    raw_citations = raw_structured.get("citations")
    if not isinstance(raw_citations, list):
        raise GoldenVerificationError(prefix + "missing explicit citation list")
    query_results = response.get("query_results")
    if not isinstance(query_results, list) or not isinstance(response.get("documents"), list):
        raise GoldenVerificationError(prefix + "missing SearchOutput retrieval evidence")
    try:
        structured = StructuredAnswer.model_validate(raw_structured)
    except ValidationError as exc:
        raise GoldenVerificationError(prefix + "invalid StructuredAnswer schema") from exc

    answers = {_normalize(expected) for expected in case.accepted_answers}
    _require(_normalize(answer) in answers, prefix + "incorrect answer or unsupported extra claim")
    _require(_normalize(answer) == _normalize(structured.answer), prefix + "structured answer disagrees with answer")
    # StructuredAnswer deduplicates citations. Reject duplicates rather than letting
    # a malformed/false citation disappear in schema normalization.
    _require(len(raw_citations) == len(structured.citations), prefix + "duplicate citations")
    if case.kind == "unanswerable":
        _require(not structured.citations, prefix + "abstention must not claim supporting citations")
        return

    _require(bool(structured.citations), prefix + "missing citations")
    covered: set[int] = set()
    for citation in structured.citations:
        matching = [
            (i, item)
            for i, item in enumerate(case.evidence)
            if citation.document_id == ids[item.document] and citation.page_number == item.page_number
        ]
        _require(bool(matching), prefix + "wrong source document or page")
        doc = manifest.document(matching[0][1].document)
        page = manifest.page(doc.key, matching[0][1].page_number)
        _require(citation.title == doc.title, prefix + "incorrect citation title")
        excerpt = _normalize(citation.excerpt)
        _require(bool(excerpt) and excerpt in _normalize(page.text), prefix + "excerpt is not verbatim source text")
        supported = {i for i, item in matching if _normalize(item.quote) in excerpt}
        _require(bool(supported), prefix + "citation omits the expected supporting quote")
        _require(bool(citation.chunk_id), prefix + "missing citation chunk ID")
        # The chunk must be in the actual retrieval results, from the same page
        # and document, and contain the exact cited excerpt.
        for query_result in query_results:
            chunk = query_result.get("chunk") if isinstance(query_result, dict) else None
            if not isinstance(chunk, dict) or chunk.get("chunk_id") != citation.chunk_id:
                continue
            metadata = chunk.get("metadata")
            if not isinstance(metadata, dict) or not isinstance(chunk.get("text"), str):
                continue
            chunk_doc_ids = [
                value for value in (chunk.get("document_id"), metadata.get("document_id")) if value is not None
            ]
            if (
                chunk_doc_ids
                and all(value == str(citation.document_id) for value in chunk_doc_ids)
                and metadata.get("page_number") == citation.page_number
                and excerpt in _normalize(chunk["text"])
            ):
                break
        else:
            raise GoldenVerificationError(prefix + "citation is absent from matching retrieved chunk evidence")
        covered.update(supported)
    _require(covered == set(range(len(case.evidence))), prefix + "not all required source quotes were cited")
