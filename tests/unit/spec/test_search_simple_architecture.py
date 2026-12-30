"""HTTP and provider-side architecture contracts for #906.

Current product entry points are exercised until the replacement is wired.
Xfails accept only ContractViolationError, raised on observed behavior, not on
missing symbols, failed calls, incorrect setup, or arbitrary exceptions.
"""

import pytest

from .behavioral_search import (
    FISCAL_2024,
    FISCAL_2025,
    HEADCOUNT,
    QUESTION_2024,
    QUESTION_2025,
    QUESTION_COMPARE,
    QUESTION_SWITCH,
    ContractViolationError,
    require_contract,
)
from .behavioral_search import (
    search_harness as _search_harness,
)

pytestmark = pytest.mark.unit
search_harness = _search_harness


def text_answer(response: dict) -> str:
    """The wire contract changes from content to answer when #906 lands."""
    answer = response.get("answer", response.get("content"))
    assert isinstance(answer, str) and answer.strip(), response
    return answer


class TestSecurityBoundary:
    @pytest.mark.xfail(
        reason="S01: chat writes user message before collection access is checked",
        strict=True,
        raises=ContractViolationError,
    )
    def test_revoked_collection_access_denied_before_any_side_effect(self, search_harness):
        h = search_harness
        h.collection_service.get_user_collections.return_value = []
        response = h.client.post(
            f"/api/conversations/{h.session_id}/messages",
            json={
                "session_id": str(h.session_id),
                "content": QUESTION_2024,
                "role": "user",
                "message_type": "question",
            },
        )
        h.retrieval.assert_not_called()
        h.model.generate_text.assert_not_called()
        assert response.status_code in (400, 403, 404, 422, 500), response.text
        h.collection_service.get_user_collections.assert_called_once_with(h.user_id)
        require_contract(
            response.status_code in (403, 404) and not h.rows(),
            f"revoked chat access returned {response.status_code}; committed rows={len(h.rows())}",
        )

    def test_stateless_search_denies_unauthorized_collection_before_retrieval(self, search_harness):
        h = search_harness
        h.collection_service.get_user_collections.return_value = []
        response = h.search(QUESTION_2024)
        assert response.status_code in (403, 404), response.text
        h.collection_service.get_collection.assert_called_once_with(h.collection_id)
        h.retrieval.assert_not_called()
        h.model.generate_text.assert_not_called()
        assert not h.rows()


class TestConversationFlow:
    @pytest.mark.xfail(
        reason="C01: first-turn pipeline unconditionally calls query rewrite",
        strict=True,
        raises=ContractViolationError,
    )
    def test_first_turn_executes_pipeline_without_rewrite(self, search_harness):
        h = search_harness
        response = h.chat(QUESTION_2024)
        assert text_answer(response) == "Grounded fixture answer."
        h.retrieval.assert_called_once()
        h.model.generate_text.assert_called_once()
        assert [m.content for m in h.rows()] == [QUESTION_2024, "Grounded fixture answer."]
        require_contract(h.rewriter.call_count == 0, f"first turn invoked rewrite {h.rewriter.call_count} time(s)")

    @pytest.mark.xfail(
        reason="C02: generation receives rewritten retrieval query rather than original follow-up",
        strict=True,
        raises=ContractViolationError,
    )
    def test_original_follow_up_is_used_for_generation_and_persistence(self, search_harness):
        h = search_harness
        h.chat(QUESTION_2024)
        h.rewriter.reset_mock()
        h.retrieval.reset_mock()
        h.model.generate_text.reset_mock()
        canonical = "What was Atlas FY2025 net income?"
        h.rewriter.side_effect = None
        h.rewriter.return_value = canonical
        h.retrieval.return_value = [h.corpus[1]]
        h.chat(QUESTION_2025)
        h.rewriter.assert_called_once()
        h.retrieval.assert_called_once()
        assert h.retrieval.call_args.kwargs["query"] == canonical
        assert h.retrieval.call_args.kwargs["collection_id"] == h.collection_id
        assert h.rows()[-2].content == QUESTION_2025
        prompts = h.prompts()
        assert len(prompts) == 1 and FISCAL_2025 in prompts[0]
        require_contract(
            prompts[0].endswith(QUESTION_2025),
            f"generation question was not the original follow-up: {prompts[0].split('QUESTION:')[-1]!r}",
        )

    def test_multi_turn_comparison_retrieves_both_years_and_uses_exact_evidence(self, search_harness):
        h = search_harness

        # Controlled semantic rewrite outputs depend on the actual query supplied
        # by the product. This is a pipeline contract, not an LLM quality claim.
        def rewrite(query: str) -> str:
            if query.startswith(QUESTION_COMPARE):
                assert "2024" in query and "2025" in query, f"comparison lost history: {query!r}"
                return "Atlas FY2024 FY2025 net income increase"
            if query.startswith(QUESTION_2025):
                assert "2024" in query, f"follow-up lost history: {query!r}"
                return "Atlas FY2025 net income"
            return query

        def retrieve(*, query, collection_id, top_k):
            assert collection_id == h.collection_id
            assert top_k > 0
            return [item for item, year in zip(h.corpus[:2], ("2024", "2025"), strict=True) if year in query]

        def answer(*, prompt, **_):
            if FISCAL_2024 in prompt and FISCAL_2025 in prompt:
                return "Atlas net income increased by CAD 4 million."
            if FISCAL_2024 in prompt:
                return "CAD 10 million."
            if FISCAL_2025 in prompt:
                return "CAD 14 million."
            raise AssertionError(f"unexpected fixture prompt: {prompt!r}")

        h.rewriter.side_effect = rewrite
        h.retrieval.side_effect = retrieve
        h.model.generate_text.side_effect = answer
        assert text_answer(h.chat(QUESTION_2024)) == "CAD 10 million."
        assert text_answer(h.chat(QUESTION_2025)) == "CAD 14 million."
        assert text_answer(h.chat(QUESTION_COMPARE)) == "Atlas net income increased by CAD 4 million."
        assert FISCAL_2024 in h.prompts()[-1] and FISCAL_2025 in h.prompts()[-1]
        assert [row.content for row in h.rows()[::2]] == [QUESTION_2024, QUESTION_2025, QUESTION_COMPARE]
        assert h.retrieval.call_count == 3
        assert h.model.generate_text.call_count == 3

    def test_explicit_topic_switch_stays_in_authorized_collection(self, search_harness):
        h = search_harness
        h.retrieval.return_value = [h.corpus[0]]
        h.model.generate_text.return_value = "CAD 10 million."
        h.chat(QUESTION_2024)
        h.retrieval.reset_mock()
        h.model.generate_text.reset_mock()
        h.retrieval.return_value = [h.corpus[2]]
        h.model.generate_text.return_value = "Atlas headcount was 300 people."
        response = h.chat(QUESTION_SWITCH)
        assert text_answer(response) == HEADCOUNT
        h.retrieval.assert_called_once()
        call = h.retrieval.call_args.kwargs
        assert call["collection_id"] == h.collection_id
        assert "headcount" in call["query"].lower()
        assert "net income" not in call["query"].lower()
        assert HEADCOUNT in h.prompts()[-1]
        assert FISCAL_2024 not in h.prompts()[-1]
        assert h.rows()[-2].content == QUESTION_SWITCH

    @pytest.mark.xfail(
        reason="C05: bounded prior completed Q/A is absent from the actual generation prompt",
        strict=True,
        raises=ContractViolationError,
    )
    def test_history_slice_includes_newest_complete_qa_without_changing_saved_transcript(self, search_harness):
        h = search_harness
        old = "old " * 1500
        h.chat(old)
        h.model.generate_text.return_value = "RECENT_ANSWER_TOKEN"
        h.chat("RECENT_QUESTION_TOKEN")
        h.model.generate_text.return_value = "Final visible answer."
        h.rewriter.side_effect = None
        h.rewriter.return_value = "Independent final query"
        h.chat("Final question")
        prompts = h.prompts()
        final_prompt = prompts[-1]
        assert h.rows()[0].content == old.strip()
        assert h.rows()[2].content == "RECENT_QUESTION_TOKEN"
        assert old not in final_prompt
        require_contract(
            "RECENT_QUESTION_TOKEN" in final_prompt and "RECENT_ANSWER_TOKEN" in final_prompt,
            "actual final prompt omits the newest complete Q/A pair",
        )


class TestGrounding:
    @pytest.mark.xfail(
        reason="G01: empty retrieved set still invokes model",
        strict=True,
        raises=ContractViolationError,
    )
    def test_empty_retrieval_returns_without_answer_generation(self, search_harness):
        h = search_harness
        h.retrieval.return_value = []
        response = h.search(QUESTION_2024, config={"cot_enabled": False})
        assert response.status_code == 200, response.text
        h.retrieval.assert_called_once()
        require_contract(
            h.model.generate_text.call_count == 0,
            f"empty retrieval invoked provider {h.model.generate_text.call_count} time(s)",
        )
        assert text_answer(response.json())
        assert not (response.json().get("sources") or response.json().get("documents"))
        assert not h.rows()

    def test_stateless_search_does_not_write_conversation_rows(self, search_harness):
        h = search_harness
        h.chat(QUESTION_2024)
        before = [(row.id, row.content) for row in h.rows()]
        response = h.search(QUESTION_2024, config={"cot_enabled": False})
        assert response.status_code == 200, response.text
        assert text_answer(response.json())
        assert [(row.id, row.content) for row in h.rows()] == before


class TestReasoningMode:
    @pytest.mark.xfail(
        reason="R01: explicit deep mode is absent at the HTTP request/response boundary",
        strict=True,
        raises=ContractViolationError,
    )
    def test_deep_mode_on_unsupported_profile_returns_explicit_422(self, search_harness):
        h = search_harness
        response = h.search(QUESTION_2024, generation_mode="deep")
        assert response.status_code == 422, response.text
        h.retrieval.assert_not_called()
        h.model.generate_text.assert_not_called()
        # A generic unknown-field validation error is not capability validation.
        require_contract(
            "unsupported" in response.text.lower() or "not support" in response.text.lower(),
            f"deep profile was not explicitly rejected as unsupported: {response.text}",
        )

    @pytest.mark.xfail(
        reason="R02: native unclosed thinking markup leaks into the final answer",
        strict=True,
        raises=ContractViolationError,
    )
    def test_unclosed_native_thinking_is_never_returned_as_success(self, search_harness):
        h = search_harness
        h.model.generate_text.return_value = "<think>UNFINISHED_PRIVATE_REASONING"
        response = h.search(QUESTION_2024, config={"cot_enabled": False})
        h.model.generate_text.assert_called_once()
        require_contract(
            response.status_code >= 400 and "UNFINISHED_PRIVATE_REASONING" not in response.text,
            f"incomplete reasoning yielded status {response.status_code} and was exposed",
        )
        assert not h.rows()

    @pytest.mark.xfail(
        reason="R02: native closed thinking markup leaks into visible answer",
        strict=True,
        raises=ContractViolationError,
    )
    def test_closed_native_thinking_is_stripped_from_answer(self, search_harness):
        h = search_harness
        h.model.generate_text.return_value = "<think>PRIVATE_REASONING</think>Final user-visible answer."
        response = h.search(QUESTION_2024, config={"cot_enabled": False})
        assert response.status_code == 200, response.text
        h.model.generate_text.assert_called_once()
        require_contract(
            text_answer(response.json()) == "Final user-visible answer.",
            "native thinking markup or its private text leaked into answer",
        )


class TestRetiredProcessRoutes:
    @pytest.mark.xfail(
        reason="#892: legacy /process POST remains callable",
        strict=True,
        raises=ContractViolationError,
    )
    def test_legacy_process_endpoint_is_not_callable(self, search_harness):
        h = search_harness
        response = h.client.post(f"/api/conversations/{h.session_id}/process", json={})
        require_contract(
            response.status_code in (404, 405),
            f"legacy /process endpoint responded with status {response.status_code}",
        )


class TestPromptBudget:
    @pytest.mark.xfail(
        reason="C05/G02: actual rendered prompt can exceed the 16384-token generation window",
        strict=True,
        raises=ContractViolationError,
    )
    def test_final_prompt_fits_context_and_does_not_split_oversized_chunk(self, search_harness):
        from tokenizers import Tokenizer, models, pre_tokenizers

        from .behavioral_search import result_for

        h = search_harness
        # Controlled offline tokenizer: one token for each whitespace-separated word.
        # Count the actual provider-bound prompt, not a second assembler's budget.
        tokenizer = Tokenizer(models.WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
        tokenizer.pre_tokenizer = pre_tokenizers.WhitespaceSplit()
        h.settings.max_context_length = 16_384
        oversized = result_for("oversized " * 17_000, "oversized")
        h.retrieval.return_value = [h.corpus[0], oversized]
        response = h.search(QUESTION_2024, config={"cot_enabled": False})
        assert response.status_code == 200, response.text
        h.model.generate_text.assert_called_once()
        prompt = h.prompts()[0]
        assert FISCAL_2024 in prompt
        count = len(tokenizer.encode(prompt).ids)
        require_contract(
            count + 1024 <= 16_384 and "oversized " not in prompt,
            f"provider got {count} input tokens against 16384 context with 1024 reserved; oversized evidence was included",
        )

    @pytest.mark.xfail(
        reason="C05: oversized current question reaches generation instead of an explicit limit response",
        strict=True,
        raises=ContractViolationError,
    )
    def test_current_question_over_context_window_is_rejected_without_generation(self, search_harness):
        from tokenizers import Tokenizer, models, pre_tokenizers

        h = search_harness
        tokenizer = Tokenizer(models.WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
        tokenizer.pre_tokenizer = pre_tokenizers.WhitespaceSplit()
        h.settings.max_context_length = 16_384
        oversized_question = "question " * 17_000
        assert len(tokenizer.encode(oversized_question).ids) > 16_384
        response = h.search(oversized_question, config={"cot_enabled": False})
        require_contract(
            response.status_code in (400, 413, 422) and h.model.generate_text.call_count == 0,
            f"oversized current input yielded HTTP {response.status_code}, provider calls={h.model.generate_text.call_count}",
        )
        assert not h.rows()

    @pytest.mark.xfail(
        reason="G01: nonempty retrieval with no chunk fitting the generation window still invokes LLM",
        strict=True,
        raises=ContractViolationError,
    )
    def test_retrieved_but_no_chunk_fits_returns_no_evidence_without_generation(self, search_harness):
        from tokenizers import Tokenizer, models, pre_tokenizers

        from .behavioral_search import result_for

        h = search_harness
        tokenizer = Tokenizer(models.WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
        tokenizer.pre_tokenizer = pre_tokenizers.WhitespaceSplit()
        h.settings.max_context_length = 16_384
        oversized = result_for("oversized " * 17_000, "oversized")
        assert len(tokenizer.encode(oversized.chunk.text).ids) > 16_384
        h.retrieval.return_value = [oversized]
        response = h.search(QUESTION_2024, config={"cot_enabled": False})
        assert response.status_code == 200, response.text
        h.retrieval.assert_called_once()
        require_contract(
            h.model.generate_text.call_count == 0,
            f"no fitting chunk but provider invoked {h.model.generate_text.call_count} time(s)",
        )
        assert not (response.json().get("sources") or response.json().get("documents"))
        assert not (response.json().get("chunk_provenance") or response.json().get("query_results"))


class TestGenerationFailure:
    @pytest.mark.xfail(
        reason="G01: operational generation failure is converted into apparent HTTP success",
        strict=True,
        raises=ContractViolationError,
    )
    def test_provider_failure_does_not_return_successful_answer(self, search_harness):
        h = search_harness
        h.model.generate_text.side_effect = RuntimeError("fixture provider failure")
        response = h.search(QUESTION_2024, config={"cot_enabled": False})
        h.model.generate_text.assert_called_once()
        h.retrieval.assert_called_once()
        assert not h.rows()
        require_contract(
            response.status_code >= 400,
            f"generation adapter failed but search returned {response.status_code}",
        )
