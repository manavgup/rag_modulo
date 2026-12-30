"""Stage 6c: multiple clickable sources with per-chunk page/doc metadata for the viewer."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from rag_solution.search.source_builder import build_sources_from_chunks
from vectordbs.data_types import (
    ChunkBBox,
    ChunkProvenanceLocation,
    DocumentChunk,
    DocumentChunkMetadata,
    QueryResult,
    Source,
)


def _chunk(chunk_id: str, doc_id: str, page: int, text: str, pages: list[int] | None = None) -> DocumentChunk:
    locs = pages or [page]
    locations = [
        ChunkProvenanceLocation(
            page_no=p,
            char_start=0,
            char_end=len(text),
            bbox=ChunkBBox(l=1.0, t=10.0, r=5.0, b=8.0, coord_origin="BOTTOMLEFT"),
        )
        for p in locs
    ]
    return DocumentChunk(
        chunk_id=chunk_id,
        document_id=doc_id,
        text=text,
        metadata=DocumentChunkMetadata(
            source=Source.PDF,
            page_number=min(locs),
            page_numbers=locs,
            locations=locations,
        ),
    )


@pytest.mark.unit
class TestSourceViewerMultiSourceSerialization:
    def test_each_source_carries_own_document_page_and_locations(self) -> None:
        results = [
            QueryResult(
                score=0.91,
                chunk=_chunk("c1", "11111111-1111-4111-8111-111111111111", 3, "STAGE6_ALPHA_MARKER ops", [3]),
                document_id="11111111-1111-4111-8111-111111111111",
            ),
            QueryResult(
                score=0.88,
                chunk=_chunk("c2", "11111111-1111-4111-8111-111111111111", 45, "STAGE6_BRAVO_MARKER revenue", [45]),
                document_id="11111111-1111-4111-8111-111111111111",
            ),
            QueryResult(
                score=0.85,
                chunk=_chunk("c3", "22222222-2222-4222-8222-222222222222", 1, "STAGE6_CHARLIE_MARKER risk", [1, 2]),
                document_id="22222222-2222-4222-8222-222222222222",
            ),
        ]
        documents = [
            SimpleNamespace(document_id="11111111-1111-4111-8111-111111111111", document_name="annual.pdf"),
            SimpleNamespace(document_id="22222222-2222-4222-8222-222222222222", document_name="appendix_b.pdf"),
        ]

        sources, _ = build_sources_from_chunks(results, documents)
        assert len(sources) == 3
        assert str(sources[0].document_id) == "11111111-1111-4111-8111-111111111111"
        assert sources[0].page_number == 3
        assert sources[1].page_number == 45
        assert str(sources[1].document_id) == "11111111-1111-4111-8111-111111111111"
        assert sources[0].original_document_name == "annual.pdf"
        assert str(sources[2].document_id) == "22222222-2222-4222-8222-222222222222"
        assert sources[2].page_number == 1
        assert sources[2].page_numbers == [1, 2]
        assert sources[2].locations is not None
        assert sources[2].locations[0].bbox is not None
        assert sources[2].locations[0].bbox.l == 1.0
        assert sources[2].locations[0].bbox.coord_origin == "BOTTOMLEFT"

    def test_document_name_never_falls_back_to_chunk_id(self) -> None:
        """Realistic ingestion: DocumentMetadata carries document_id + filename."""
        doc_id = "33333333-3333-4333-8333-333333333333"
        chunk_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        results = [
            QueryResult(
                score=0.9,
                chunk=_chunk(chunk_id, doc_id, 44, "Total revenue $67,535 million"),
                document_id=doc_id,
            ),
        ]
        # Empty metadata previously made document_name == chunk_id.
        sources_empty, _ = build_sources_from_chunks(results, [])
        assert sources_empty[0].document_name != chunk_id
        assert sources_empty[0].original_document_name != chunk_id

        from vectordbs.data_types import DocumentMetadata

        docs = [DocumentMetadata(document_id=doc_id, document_name="ibm-2025-full.pdf")]
        sources, _ = build_sources_from_chunks(results, docs)
        assert sources[0].document_name == "ibm-2025-full.pdf"
        assert sources[0].original_document_name == "ibm-2025-full.pdf"
        assert sources[0].page_number == 44
        assert sources[0].chunk_id == chunk_id
