"""Stage 6a: chunk location fields at ingestion (page list, bbox / char spans)."""

from __future__ import annotations

import json
from unittest.mock import Mock

import pytest

from core.config import Settings, get_settings
from rag_solution.data_ingestion.docling_processor import DoclingProcessor
from vectordbs.chunk_location_codec import decode_chunk_location, encode_chunk_location
from vectordbs.data_types import ChunkBBox, ChunkProvenanceLocation, DocumentChunkMetadata, EmbeddedChunk, Source


@pytest.mark.unit
class TestDoclingChunkLocationIngestion:
    """Real Docling on fixture PDF — location metadata on chunks."""

    @pytest.fixture
    def docling_processor(self) -> DoclingProcessor:
        settings = get_settings()
        return DoclingProcessor(settings)

    def test_multi_page_fixture_stores_page_numbers_and_spans(self, docling_processor: DoclingProcessor) -> None:
        fixture = "tests/test_data/multi_page_timing.pdf"
        doc = docling_processor._process_document_sync(fixture, "doc-stage6a-fixture")
        assert doc.chunks, "expected at least one chunk from fixture PDF"
        chunk = doc.chunks[0]
        assert chunk.metadata is not None
        assert chunk.metadata.page_numbers is not None
        assert len(chunk.metadata.page_numbers) >= 2, "fixture spans multiple pages"
        assert chunk.metadata.page_number == min(chunk.metadata.page_numbers)
        assert chunk.metadata.locations, "expected per-page location spans"
        pages_in_locations = {loc.page_no for loc in chunk.metadata.locations}
        assert pages_in_locations == set(chunk.metadata.page_numbers)
        for loc in chunk.metadata.locations:
            assert loc.char_start is not None and loc.char_end is not None
            assert loc.char_end >= loc.char_start
            assert loc.bbox is not None
            assert loc.bbox.r > loc.bbox.l
            assert loc.bbox.t >= loc.bbox.b

    def test_embedded_chunk_vector_metadata_includes_location(self, docling_processor: DoclingProcessor) -> None:
        fixture = "tests/test_data/multi_page_timing.pdf"
        doc = docling_processor._process_document_sync(fixture, "doc-meta")
        chunk = doc.chunks[0]
        embedded = EmbeddedChunk.from_chunk(chunk, embeddings=[0.1, 0.2, 0.3])
        meta = embedded.to_vector_metadata()
        assert "page_numbers" in meta
        assert isinstance(meta["page_numbers"], list)
        assert "locations" in meta
        assert isinstance(meta["locations"], list)
        assert meta["locations"][0].get("bbox") is not None


@pytest.mark.unit
class TestChunkLocationCodec:
    def test_roundtrip_preserves_bbox_and_pages(self) -> None:
        metadata = DocumentChunkMetadata(
            source=Source.PDF,
            page_number=1,
            page_numbers=[1, 2],
            locations=[
                ChunkProvenanceLocation(
                    page_no=1,
                    char_start=0,
                    char_end=10,
                    bbox=ChunkBBox(l=1.0, t=2.0, r=3.0, b=0.5, coord_origin="BOTTOMLEFT"),
                )
            ],
        )
        payload = encode_chunk_location(metadata)
        assert isinstance(payload, str)
        restored = decode_chunk_location(payload)
        assert restored["page_numbers"] == [1, 2]
        assert restored["locations"][0]["bbox"]["l"] == 1.0

    def test_decode_empty_returns_none_fields(self) -> None:
        empty = {"page_numbers": None, "locations": None, "section_title": None, "headings": None}
        assert decode_chunk_location("") == empty
        assert decode_chunk_location("{}") == empty


@pytest.mark.unit
class TestMilvusChunkLocationField:
    """Milvus schema includes chunk_location_json and round-trips on insert payload."""

    def test_schema_includes_chunk_location_field(self) -> None:
        from vectordbs.milvus_store import _create_schema

        settings = Mock(spec=Settings)
        settings.embedding_field = "embeddings"
        settings.embedding_dim = 3
        names = [f.name for f in _create_schema(settings)]
        assert "chunk_location_json" in names

    def test_location_json_column_serializes_metadata(self) -> None:
        metadata = DocumentChunkMetadata(
            source=Source.PDF,
            page_numbers=[1],
            locations=[
                ChunkProvenanceLocation(page_no=1, char_start=0, char_end=5, bbox=ChunkBBox(l=0, t=1, r=2, b=0))
            ],
        )
        encoded = encode_chunk_location(metadata)
        parsed = json.loads(encoded)
        assert parsed["page_numbers"] == [1]
        assert len(parsed["locations"]) == 1
