"""Structured-output retirement contracts through actual search and history routes."""

from types import SimpleNamespace

import pytest

from rag_solution.models import ConversationMessage
from rag_solution.schemas.structured_output_schema import StructuredAnswer

from .behavioral_search import QUESTION_2024, ContractViolationError, require_contract
from .behavioral_search import search_harness as _search_harness

pytestmark = pytest.mark.unit
search_harness = _search_harness


class TestStructuredRemovalCompanion:
    @pytest.mark.xfail(
        reason="#931: old structured-generation flag still invokes structured provider branch",
        strict=True,
        raises=ContractViolationError,
    )
    def test_legacy_structured_mode_does_not_invoke_separate_generation_path(self, search_harness):
        h = search_harness
        h.model.generate_structured_output.return_value = (
            StructuredAnswer(answer="Legacy structured result.", confidence=0.8),
            SimpleNamespace(total_tokens=10),
        )
        response = h.search(QUESTION_2024, config={"cot_enabled": False, "structured_output_enabled": True})
        assert response.status_code == 200, response.text
        h.retrieval.assert_called_once()
        require_contract(
            h.model.generate_structured_output.call_count == 0 and h.model.generate_text.call_count == 1,
            f"structured provider calls={h.model.generate_structured_output.call_count}; regular={h.model.generate_text.call_count}",
        )
        assert response.json()["answer"] == "Grounded fixture answer."

    @pytest.mark.xfail(
        reason="#931: legacy structured-answer metadata is still exposed to the client",
        strict=True,
        raises=ContractViolationError,
    )
    def test_historical_structured_metadata_not_returned_but_sources_preserved(self, search_harness):
        h = search_harness
        source = {"document_name": "Atlas", "content": "Verified excerpt", "metadata": {"chunk_id": "atlas-legacy"}}
        h.db.add(
            ConversationMessage(
                session_id=h.session_id,
                role="assistant",
                message_type="answer",
                content="Legacy answer.",
                message_metadata={
                    "sources": [source],
                    "structured_answer": {"answer": "LEGACY_STRUCTURED_ONLY"},
                },
            )
        )
        h.db.commit()
        response = h.client.get(f"/api/conversations/{h.session_id}/messages")
        assert response.status_code == 200, response.text
        messages = response.json()
        assert len(messages) == 1
        assert messages[0]["content"] == "Legacy answer."
        assert messages[0]["sources"] == [source]
        require_contract(
            "LEGACY_STRUCTURED_ONLY" not in response.text,
            "deprecated structured-answer field is still exposed by the history endpoint",
        )
        assert "LEGACY_STRUCTURED_ONLY" in str(h.rows()[0].message_metadata)
