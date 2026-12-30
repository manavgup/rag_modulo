"""Native reasoning acceptance exercised through the existing HTTP entry point."""

import pytest

from rag_solution.schemas.chain_of_thought_schema import ChainOfThoughtOutput, ReasoningStep

from .behavioral_search import ContractViolationError, require_contract
from .behavioral_search import search_harness as _search_harness

pytestmark = pytest.mark.unit
search_harness = _search_harness


class TestReasoningCompanion:
    @pytest.mark.xfail(
        reason="R01: complex stateless request invokes legacy CoT even though fast is the default",
        strict=True,
        raises=ContractViolationError,
    )
    def test_default_fast_does_not_invoke_legacy_chain_for_complex_question(self, search_harness):
        h = search_harness
        question = "Compare the net income of Atlas in FY2024 and FY2025."
        h.cot.execute_chain_of_thought.return_value = ChainOfThoughtOutput(
            original_question=question,
            final_answer="Legacy chain result.",
            reasoning_steps=[ReasoningStep(step_number=1, question=question, intermediate_answer="Legacy step.")],
        )
        response = h.search(question)
        assert response.status_code == 200, response.text
        h.retrieval.assert_called_once()
        require_contract(
            h.cot.execute_chain_of_thought.call_count == 0 and h.model.generate_text.call_count == 1,
            f"legacy CoT calls={h.cot.execute_chain_of_thought.call_count}; generation calls={h.model.generate_text.call_count}",
        )
        assert response.json()["answer"]


class TestReasoningPersistence:
    @pytest.mark.xfail(
        reason="R02: native reasoning leaks into persisted assistant message",
        strict=True,
        raises=ContractViolationError,
    )
    def test_closed_thinking_not_exposed_or_persisted_in_chat(self, search_harness, caplog):
        h = search_harness
        caplog.set_level("INFO")
        h.model.generate_text.return_value = "<think>PRIVATE_COT_TOKEN</think>Final answer."
        response = h.chat("What did Atlas report?")
        h.model.generate_text.assert_called_once()
        rows = h.rows()
        assert len(rows) == 2 and rows[0].content == "What did Atlas report?"
        require_contract(
            "PRIVATE_COT_TOKEN" not in str(response)
            and "PRIVATE_COT_TOKEN" not in str(rows[1].content)
            and "PRIVATE_COT_TOKEN" not in str(rows[1].message_metadata)
            and "PRIVATE_COT_TOKEN" not in caplog.text,
            "provider-native internal thinking appeared on the wire or in stored assistant data",
        )
        assert rows[1].content == "Final answer."
