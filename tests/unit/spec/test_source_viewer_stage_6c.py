"""Stage 6c: multiple clickable sources with per-chunk page/doc metadata for the viewer."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from rag_solution.services.message_processing_orchestrator import MessageProcessingOrchestrator
from vectordbs.data_types import ChunkBBox, ChunkProvenanceLocation, DocumentChunk, DocumentChunkMetadata, Source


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
        orchestrator = MessageProcessingOrchestrator.__new__(MessageProcessingOrchestrator)
        orchestrator.settings = SimpleNamespace(generation_top_k=10)
        results = [
            SimpleNamespace(
                score=0.91,
                chunk=_chunk("c1", "annual-doc", 3, "STAGE6_ALPHA_MARKER ops", [3]),
            ),
            SimpleNamespace(
                score=0.88,
                chunk=_chunk("c2", "annual-doc", 45, "STAGE6_BRAVO_MARKER revenue", [45]),
            ),
            SimpleNamespace(
                score=0.85,
                chunk=_chunk("c3", "appendix-doc", 1, "STAGE6_CHARLIE_MARKER risk", [1, 2]),
            ),
        ]
        documents = [
            SimpleNamespace(document_id="annual-doc", document_name="annual.pdf"),
            SimpleNamespace(document_id="appendix-doc", document_name="appendix_b.pdf"),
        ]

        serialized = orchestrator._serialize_documents(documents=documents, query_results=results)
        assert len(serialized) == 3
        assert serialized[0]["metadata"]["document_id"] == "annual-doc"
        assert serialized[0]["metadata"]["page_number"] == 3
        assert serialized[1]["metadata"]["page_number"] == 45
        assert serialized[1]["metadata"]["document_id"] == "annual-doc"
        assert serialized[0]["metadata"]["original_document_name"] == "annual.pdf"
        assert serialized[2]["metadata"]["document_id"] == "appendix-doc"
        assert serialized[2]["metadata"]["page_number"] == 1
        assert len(serialized[2]["metadata"]["page_numbers"]) == 2
        assert serialized[2]["metadata"]["locations"][0]["bbox"]["l"] == 1.0
