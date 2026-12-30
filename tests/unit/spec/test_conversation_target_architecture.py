"""Companion legacy history and requested-mode contracts through real HTTP."""

import pytest

from rag_solution.models import ConversationMessage

from .behavioral_search import ContractViolationError, require_contract
from .behavioral_search import search_harness as _search_harness

pytestmark = pytest.mark.unit
search_harness = _search_harness


class TestConversationCompanion:
    @pytest.mark.xfail(
        reason="R01: chat endpoint has no explicit unsupported-profile response for deep",
        strict=True,
        raises=ContractViolationError,
    )
    def test_requested_deep_mode_chat_rejects_unsupported_profile_before_side_effect(self, search_harness):
        h = search_harness
        response = h.client.post(
            f"/api/conversations/{h.session_id}/messages",
            json={
                "session_id": str(h.session_id),
                "content": "What did Atlas report?",
                "role": "user",
                "message_type": "question",
                "generation_mode": "deep",
            },
        )
        require_contract(
            response.status_code == 422
            and ("unsupported" in response.text.lower() or "not support" in response.text.lower())
            and h.model.generate_text.call_count == 0
            and h.retrieval.call_count == 0
            and not h.rows(),
            f"unsupported chat mode yielded {response.status_code}; model calls={h.model.generate_text.call_count}",
        )

    def test_legacy_conversation_reads_preserve_saved_answer_and_sources(self, search_harness):
        h = search_harness
        source = {"document_name": "Atlas", "content": "Atlas legacy source", "metadata": {"chunk_id": "atlas-legacy"}}
        h.db.add(
            ConversationMessage(
                session_id=h.session_id,
                role="assistant",
                message_type="answer",
                content="Legacy answer.",
                message_metadata={"sources": [source], "structured_answer": {"answer": "Legacy answer."}},
            )
        )
        h.db.commit()
        response = h.client.get(f"/api/conversations/{h.session_id}/messages")
        assert response.status_code == 200, response.text
        messages = response.json()
        assert len(messages) == 1
        assert messages[0]["content"] == "Legacy answer."
        assert messages[0]["sources"] == [source]
        h.retrieval.assert_not_called()
        h.model.generate_text.assert_not_called()
