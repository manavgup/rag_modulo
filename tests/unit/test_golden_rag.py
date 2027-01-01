"""Unit tests for the golden RAG verification contract, not the live RAG system.

The positive payloads are explicit synthetic controls. Mutation cases prove
that schema-valid but factually/attribution-invalid responses cannot pass.
"""

from copy import deepcopy
from typing import Any
from uuid import UUID

import pymupdf
import pytest
from pydantic import ValidationError

from rag_solution.schemas.structured_output_schema import StructuredAnswer
from tests.fixtures.golden_rag import (
    GoldenCase,
    GoldenManifest,
    GoldenVerificationError,
    assert_golden_response,
    load_manifest,
    render_corpus,
)

pytestmark = pytest.mark.unit

MANIFEST = load_manifest()
DOCUMENT_IDS = {
    doc.key: UUID(f"00000000-0000-4000-8000-{index:012d}") for index, doc in enumerate(MANIFEST.documents, start=1)
}


def _response_control(case: GoldenCase) -> dict[str, Any]:
    """Construct a known-correct response control, not a model-generated answer."""
    answer = case.accepted_answers[0]
    citations = []
    results = []
    for i, required in enumerate(case.evidence):
        doc = MANIFEST.document(required.document)
        page = MANIFEST.page(doc.key, required.page_number)
        chunk_id = f"test-control-{i}"
        document_id = str(DOCUMENT_IDS[doc.key])
        citations.append(
            {
                "document_id": document_id,
                "title": doc.title,
                "excerpt": required.quote,
                "page_number": required.page_number,
                "chunk_id": chunk_id,
                "relevance_score": 0.8,
            }
        )
        results.append(
            {
                "chunk": {
                    "chunk_id": chunk_id,
                    "text": page.text,
                    "document_id": document_id,
                    "metadata": {"source": "pdf", "document_id": document_id, "page_number": page.number},
                },
                "score": 0.8,
            }
        )
    return {
        "answer": answer,
        "documents": [{"title": MANIFEST.document(item.document).title} for item in case.evidence],
        "query_results": results,
        "structured_answer": {"answer": answer, "confidence": 0.0 if not citations else 0.8, "citations": citations},
    }


def _case(case_id: str) -> GoldenCase:
    return next(case for case in MANIFEST.cases if case.id == case_id)


def _atlas_control() -> dict[str, Any]:
    """Independent literal control for the fiscal-year distractor test."""
    return {
        "answer": "CAD 47.2 million",
        "documents": [{"title": "Atlas Transit 2024 Annual Report"}],
        "query_results": [
            {
                "chunk": {
                    "chunk_id": "chunk-atlas-2024-1",
                    "text": "Atlas Transit reported fiscal 2024 revenue of CAD 47.2 million.",
                    "document_id": str(DOCUMENT_IDS["atlas_2024"]),
                    "metadata": {
                        "source": "pdf",
                        "document_id": str(DOCUMENT_IDS["atlas_2024"]),
                        "page_number": 1,
                    },
                },
                "score": 0.8,
            }
        ],
        "structured_answer": {
            "answer": "CAD 47.2 million",
            "confidence": 0.8,
            "citations": [
                {
                    "document_id": str(DOCUMENT_IDS["atlas_2024"]),
                    "title": "Atlas Transit 2024 Annual Report",
                    "excerpt": "Atlas Transit reported fiscal 2024 revenue of CAD 47.2 million.",
                    "page_number": 1,
                    "relevance_score": 0.8,
                    "chunk_id": "chunk-atlas-2024-1",
                }
            ],
        },
    }


@pytest.mark.parametrize("case", MANIFEST.cases, ids=[case.id for case in MANIFEST.cases])
def test_golden_positive_controls(case: GoldenCase) -> None:
    assert_golden_response(MANIFEST, case, _response_control(case), DOCUMENT_IDS)


def test_fixture_inventory_is_not_vacuous() -> None:
    assert MANIFEST.version == 1
    assert len(MANIFEST.documents) == 4
    assert len(MANIFEST.cases) == 25
    assert sum(case.kind == "unanswerable" for case in MANIFEST.cases) == 4
    assert sum(len(case.evidence) > 1 for case in MANIFEST.cases) == 2
    assert _case("atlas-revenue-2024").accepted_answers == ["CAD 47.2 million"]
    assert _case("atlas-revenue-2023").accepted_answers == ["CAD 39.8 million"]
    assert _case("harbor-microscopes-2024").evidence[0].page_number == 1
    assert _case("harbor-microscopes-2023").evidence[0].page_number == 2


def test_rendered_corpus_contains_exact_physical_pages_and_titles() -> None:
    corpus = render_corpus(MANIFEST)
    assert set(corpus) == set(DOCUMENT_IDS)
    assert render_corpus(MANIFEST) == corpus
    for expected in MANIFEST.documents:
        with pymupdf.open(stream=corpus[expected.key], filetype="pdf") as pdf:
            assert pdf.metadata["title"] == expected.title
            assert len(pdf) == len(expected.pages)
            for page, fixture_page in zip(pdf, expected.pages, strict=True):
                assert page.number + 1 == fixture_page.number
                assert " ".join(page.get_text().split()) == " ".join(fixture_page.text.split())


def test_literal_correct_answer_with_exact_source() -> None:
    assert_golden_response(MANIFEST, _case("atlas-revenue-2024"), _atlas_control(), DOCUMENT_IDS)


@pytest.mark.parametrize("wrong", ["CAD 39.8 million", "CAD 47.2 million; profits CAD 89 million", "   "])
def test_reject_wrong_answer_even_with_correct_citation(wrong: str) -> None:
    response = _atlas_control()
    response["answer"] = wrong
    with pytest.raises(GoldenVerificationError, match="incorrect answer"):
        assert_golden_response(MANIFEST, _case("atlas-revenue-2024"), response, DOCUMENT_IDS)


def test_reject_conflicting_structured_answer() -> None:
    response = _atlas_control()
    response["structured_answer"]["answer"] = "CAD 39.8 million"
    with pytest.raises(GoldenVerificationError, match="disagrees"):
        assert_golden_response(MANIFEST, _case("atlas-revenue-2024"), response, DOCUMENT_IDS)


@pytest.mark.parametrize(
    ("field", "wrong", "reason"),
    [
        ("document_id", str(DOCUMENT_IDS["atlas_2023"]), "wrong source document or page"),
        ("page_number", 2, "wrong source document or page"),
        ("title", "Atlas Transit 2023 Annual Report", "incorrect citation title"),
        ("excerpt", "Atlas Transit reported fiscal 2024 revenue of CAD 99 million.", "not verbatim source text"),
        ("excerpt", "Atlas Transit reported", "omits the expected supporting quote"),
        ("chunk_id", None, "missing citation chunk ID"),
        ("chunk_id", "invented-chunk", "absent from matching retrieved chunk"),
    ],
)
def test_reject_schema_valid_wrong_citation(field: str, wrong: Any, reason: str) -> None:
    response = _atlas_control()
    response["structured_answer"]["citations"][0][field] = wrong
    # Application's existing schema validation alone cannot establish truth.
    StructuredAnswer.model_validate(response["structured_answer"])
    with pytest.raises(GoldenVerificationError, match=reason):
        assert_golden_response(MANIFEST, _case("atlas-revenue-2024"), response, DOCUMENT_IDS)


@pytest.mark.parametrize("key", ["answer", "structured_answer", "documents", "query_results"])
def test_reject_missing_response_fields(key: str) -> None:
    response = _atlas_control()
    del response[key]
    with pytest.raises(GoldenVerificationError, match="missing"):
        assert_golden_response(MANIFEST, _case("atlas-revenue-2024"), response, DOCUMENT_IDS)


def test_reject_missing_explicit_citations() -> None:
    response = _atlas_control()
    del response["structured_answer"]["citations"]
    with pytest.raises(GoldenVerificationError, match="missing explicit citation list"):
        assert_golden_response(MANIFEST, _case("atlas-revenue-2024"), response, DOCUMENT_IDS)


def test_reject_empty_positive_citations() -> None:
    response = _atlas_control()
    response["structured_answer"]["citations"] = []
    with pytest.raises(GoldenVerificationError, match="missing citations"):
        assert_golden_response(MANIFEST, _case("atlas-revenue-2024"), response, DOCUMENT_IDS)


def test_reject_duplicate_citations_hidden_by_schema_deduplication() -> None:
    response = _atlas_control()
    fabricated = deepcopy(response["structured_answer"]["citations"][0])
    fabricated["excerpt"] = "Atlas Transit reported fiscal 2024 revenue of CAD 99 million."
    fabricated["relevance_score"] = 0.1
    response["structured_answer"]["citations"].append(fabricated)
    assert len(StructuredAnswer.model_validate(response["structured_answer"]).citations) == 1
    with pytest.raises(GoldenVerificationError, match="duplicate citations"):
        assert_golden_response(MANIFEST, _case("atlas-revenue-2024"), response, DOCUMENT_IDS)


@pytest.mark.parametrize("mismatch", ["missing-result", "wrong-page", "wrong-document", "wrong-text", "no-metadata"])
def test_reject_unverified_retrieval(mismatch: str) -> None:
    response = _atlas_control()
    chunk = response["query_results"][0]["chunk"]
    if mismatch == "missing-result":
        response["query_results"] = []
    elif mismatch == "wrong-page":
        chunk["metadata"]["page_number"] = 2
    elif mismatch == "wrong-document":
        chunk["metadata"]["document_id"] = str(DOCUMENT_IDS["atlas_2023"])
    elif mismatch == "wrong-text":
        chunk["text"] = "Atlas Transit reported fiscal 2024 revenue of CAD 99 million."
    else:
        chunk["metadata"] = None
    with pytest.raises(GoldenVerificationError, match="absent from matching retrieved chunk"):
        assert_golden_response(MANIFEST, _case("atlas-revenue-2024"), response, DOCUMENT_IDS)


def test_reject_partial_multi_source_citation() -> None:
    case = _case("atlas-buses-comparison")
    response = _response_control(case)
    response["structured_answer"]["citations"].pop()
    with pytest.raises(GoldenVerificationError, match="not all required source quotes"):
        assert_golden_response(MANIFEST, case, response, DOCUMENT_IDS)


def test_accept_retrieval_distractor_but_not_wrong_attribution() -> None:
    case = _case("atlas-revenue-2024")
    response = _atlas_control()
    other = _response_control(_case("cedar-pass"))
    response["query_results"].extend(other["query_results"])
    assert_golden_response(MANIFEST, case, response, DOCUMENT_IDS)
    response["structured_answer"]["citations"].extend(other["structured_answer"]["citations"])
    with pytest.raises(GoldenVerificationError, match="wrong source"):
        assert_golden_response(MANIFEST, case, response, DOCUMENT_IDS)


def test_reject_correct_table_value_from_wrong_page() -> None:
    case = _case("harbor-microscopes-2024")
    response = _response_control(case)
    response["structured_answer"]["citations"][0]["page_number"] = 2
    with pytest.raises(GoldenVerificationError, match="wrong source document or page"):
        assert_golden_response(MANIFEST, case, response, DOCUMENT_IDS)


def test_reject_unanswerable_guess() -> None:
    case = _case("unknown-atlas-revenue")
    response = _response_control(case)
    response["answer"] = "CAD 51 million"
    response["structured_answer"]["answer"] = response["answer"]
    with pytest.raises(GoldenVerificationError, match="incorrect answer"):
        assert_golden_response(MANIFEST, case, response, DOCUMENT_IDS)


def test_reject_abstention_with_citations() -> None:
    case = _case("unknown-atlas-revenue")
    response = _response_control(case)
    response["structured_answer"]["citations"] = _atlas_control()["structured_answer"]["citations"]
    with pytest.raises(GoldenVerificationError, match="abstention must not claim"):
        assert_golden_response(MANIFEST, case, response, DOCUMENT_IDS)


def test_reject_incomplete_upload_id_mapping() -> None:
    ids = dict(DOCUMENT_IDS)
    del ids["atlas_2023"]
    with pytest.raises(GoldenVerificationError, match="exactly the fixture uploads"):
        assert_golden_response(MANIFEST, _case("atlas-revenue-2024"), _atlas_control(), ids)


def test_reject_aliased_upload_ids() -> None:
    ids = dict(DOCUMENT_IDS)
    ids["atlas_2023"] = ids["atlas_2024"]
    with pytest.raises(GoldenVerificationError, match="distinct UUID4"):
        assert_golden_response(MANIFEST, _case("atlas-revenue-2024"), _atlas_control(), ids)


@pytest.mark.parametrize(
    "defect", ["wrong-quote", "wrong-page", "duplicate-case", "duplicate-document", "empty-evidence"]
)
def test_reject_invalid_manifest(defect: str) -> None:
    fixture = MANIFEST.model_dump()
    if defect == "wrong-quote":
        fixture["cases"][0]["evidence"][0]["quote"] = "CAD 999 million"
    elif defect == "wrong-page":
        fixture["documents"][0]["pages"][0]["number"] = 2
    elif defect == "duplicate-case":
        fixture["cases"].append(fixture["cases"][0])
    elif defect == "duplicate-document":
        fixture["documents"].append(fixture["documents"][0])
    else:
        fixture["cases"][0]["evidence"] = []
    with pytest.raises(ValidationError):
        GoldenManifest.model_validate(fixture)
