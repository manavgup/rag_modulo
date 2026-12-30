"""Explicit answer when retrieval cannot ground generation."""

NO_EVIDENCE_ANSWER = (
    "I could not find relevant information in the collection to answer this question."
)


def no_evidence_response_dict() -> dict[str, object]:
    return {
        "answer": NO_EVIDENCE_ANSWER,
        "sources": [],
        "chunk_provenance": [],
        "documents": [],
        "query_results": [],
    }