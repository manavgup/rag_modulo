"""Issue #890: Docling section headings survive ingest and source serialization."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pymupdf
import pytest

from core.config import get_settings
from rag_solution.data_ingestion.docling_processor import DoclingProcessor
from rag_solution.search.source_builder import build_sources_from_chunks
from vectordbs.chunk_location_codec import apply_decoded_location, decode_chunk_location, encode_chunk_location
from vectordbs.data_types import DocumentChunk, DocumentChunkMetadata, QueryResult, Source

HEADING_ORBIT = "Orbital Mechanics Overview"
HEADING_THERMAL = "Thermal Control Subsystem"
BODY_ORBIT = "The spacecraft uses reaction wheels to hold inertial attitude during cruise."
BODY_THERMAL = "Loop heat pipes reject payload waste heat to the deep-space radiator panels."


def _write_heading_pdf(path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), HEADING_ORBIT, fontsize=22)
    page.insert_text((72, 120), BODY_ORBIT, fontsize=12)
    page.insert_text((72, 220), HEADING_THERMAL, fontsize=22)
    page.insert_text((72, 268), BODY_THERMAL, fontsize=12)
    doc.save(path)
    doc.close()


@pytest.mark.unit
class TestDoclingSectionHeadings:
    @pytest.fixture
    def heading_pdf(self, tmp_path: Path) -> Path:
        pdf_path = tmp_path / "mission-handbook.pdf"
        _write_heading_pdf(pdf_path)
        return pdf_path

    @pytest.fixture
    def docling_processor(self) -> DoclingProcessor:
        return DoclingProcessor(get_settings())

    def test_docling_chunk_preserves_section_title(
        self, docling_processor: DoclingProcessor, heading_pdf: Path
    ) -> None:
        document = docling_processor._process_document_sync(str(heading_pdf), "doc-headings-890")
        assert document.chunks, "Docling produced no chunks from the heading PDF"

        orbit_chunks = [c for c in document.chunks if c.text and BODY_ORBIT[:24] in c.text]
        thermal_chunks = [c for c in document.chunks if c.text and BODY_THERMAL[:24] in c.text]
        assert orbit_chunks, f"missing orbit body in chunks: {[c.text for c in document.chunks]}"
        assert thermal_chunks, f"missing thermal body in chunks: {[c.text for c in document.chunks]}"

        for chunk in orbit_chunks:
            assert chunk.metadata is not None
            assert chunk.metadata.section_title == HEADING_ORBIT
            assert chunk.metadata.headings
            assert HEADING_ORBIT in chunk.metadata.headings

        for chunk in thermal_chunks:
            assert chunk.metadata is not None
            assert chunk.metadata.section_title == HEADING_THERMAL
            assert chunk.metadata.headings
            assert HEADING_THERMAL in chunk.metadata.headings

        results = [
            QueryResult(score=0.9, chunk=chunk, document_id=chunk.document_id)
            for chunk in document.chunks
            if chunk.text
        ]
        sources, _ = build_sources_from_chunks(
            results,
            [SimpleNamespace(document_id="doc-headings-890", document_name="mission-handbook.pdf")],
        )
        orbit_sources = [s for s in sources if BODY_ORBIT[:24] in s.excerpt]
        thermal_sources = [s for s in sources if BODY_THERMAL[:24] in s.excerpt]
        assert orbit_sources
        assert thermal_sources
        assert orbit_sources[0].section_title == HEADING_ORBIT
        assert orbit_sources[0].document_name == f"mission-handbook.pdf - {HEADING_ORBIT}"
        assert orbit_sources[0].original_document_name == "mission-handbook.pdf"
        assert thermal_sources[0].section_title == HEADING_THERMAL
        assert thermal_sources[0].document_name == f"mission-handbook.pdf - {HEADING_THERMAL}"

    def test_codec_roundtrip_keeps_section_with_locations(self) -> None:
        metadata = DocumentChunkMetadata(
            source=Source.PDF,
            page_number=1,
            page_numbers=[1],
            headings=[HEADING_ORBIT],
            section_title=HEADING_ORBIT,
        )
        encoded = encode_chunk_location(metadata)
        decoded = decode_chunk_location(encoded)
        assert decoded["section_title"] == HEADING_ORBIT
        assert decoded["headings"] == [HEADING_ORBIT]
        restored = apply_decoded_location(
            DocumentChunkMetadata(source=Source.PDF, page_number=1),
            encoded,
        )
        assert restored.section_title == HEADING_ORBIT
        assert restored.headings == [HEADING_ORBIT]
        assert restored.page_numbers == [1]

    def test_create_chunk_keeps_heading_fields(self, docling_processor: DoclingProcessor) -> None:
        chunk = docling_processor._create_chunk(
            BODY_ORBIT,
            {
                "page_number": 1,
                "chunk_number": 0,
                "headings": [HEADING_ORBIT],
                "section_title": HEADING_ORBIT,
            },
            "doc-123",
        )
        assert chunk.metadata is not None
        assert chunk.metadata.section_title == HEADING_ORBIT
        assert chunk.metadata.headings == [HEADING_ORBIT]
        assert isinstance(chunk, DocumentChunk)
