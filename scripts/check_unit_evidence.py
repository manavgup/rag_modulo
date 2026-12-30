"""Require full-unit execution to match the audited main baseline.

Baseline: main d0bff4b, Unit Tests run 52007181611 (2026-12-26):
2316 passing tests, 21 existing skips, coverage 10702/20777 (51.51%).
The coverage floor is enforced by pytest-cov in 04-pytest.yml (#689/#690).
A new skip or xfail requires explicit review; neither counts as a passing test.
"""

import sys
from pathlib import Path
from xml.etree import ElementTree

MINIMUM_PASSES = 2316
DEPRECATION = "tests.unit.services.test_conversation_service_deprecation"
PERFORMANCE = "tests.unit.services.test_conversation_service_performance"
# Spec acceptance xfails (docs/specs/search-target-architecture.md, PR #906).
# Existing skips only. Their exact reasons are recorded in the JUnit artifact
# and the -rs log. New skips require investigation, not automatic acceptance.
KNOWN_SKIPS = {
    *(
        (DEPRECATION, test)
        for test in (
            "test_old_conversation_service_emits_deprecation_warning",
            "test_old_summarization_service_emits_deprecation_warning",
            "test_deprecation_warning_mentions_phase_7_removal",
            "test_deprecation_warning_mentions_unified_service",
            "test_old_service_create_session_still_works",
            "test_old_service_summarization_still_works",
            "test_unified_service_has_all_session_methods",
            "test_unified_service_has_all_summarization_methods",
            "test_unified_service_method_signatures_compatible",
            "test_unified_service_returns_same_schema_types",
            "test_unified_service_handles_same_exceptions",
            "test_unified_service_property_access_compatible",
            "test_migration_path_from_old_to_new_service",
            "test_unified_service_database_session_handling",
        )
    ),
    *(
        (PERFORMANCE, test)
        for test in (
            "test_list_sessions_uses_single_query",
            "test_add_message_minimal_queries",
            "test_session_user_loaded_without_lazy_loading",
            "test_session_collection_loaded_without_lazy_loading",
            "test_list_sessions_response_time_under_10ms",
            "test_get_session_response_time_under_5ms",
            "test_cached_entities_performance_improvement",
        )
    ),
    (
        "tests.unit.spec.test_search_atomicity_and_grounding.TestAtomicTurn",
        "test_failed_assistant_insert_rolls_back_user_message",
    ),
    (
        "tests.unit.spec.test_search_atomicity_and_grounding.TestGroundedPromptEvidence",
        "test_omitted_chunk_cannot_be_returned_as_citation",
    ),
    (
        "tests.unit.spec.test_search_atomicity_and_grounding.TestGroundedPromptEvidence",
        "test_reported_sources_and_provenance_match_actual_prompt",
    ),
    (
        "tests.unit.spec.test_search_simple_architecture.TestConversationFlow",
        "test_first_turn_executes_pipeline_without_rewrite",
    ),
    (
        "tests.unit.spec.test_search_simple_architecture.TestConversationFlow",
        "test_history_slice_includes_newest_complete_qa_without_changing_saved_transcript",
    ),
    (
        "tests.unit.spec.test_search_simple_architecture.TestConversationFlow",
        "test_original_follow_up_is_used_for_generation_and_persistence",
    ),
    (
        "tests.unit.spec.test_search_simple_architecture.TestGenerationFailure",
        "test_provider_failure_does_not_return_successful_answer",
    ),
    (
        "tests.unit.spec.test_search_simple_architecture.TestGrounding",
        "test_empty_retrieval_returns_without_answer_generation",
    ),
    (
        "tests.unit.spec.test_search_simple_architecture.TestPromptBudget",
        "test_current_question_over_context_window_is_rejected_without_generation",
    ),
    (
        "tests.unit.spec.test_search_simple_architecture.TestPromptBudget",
        "test_final_prompt_fits_context_and_does_not_split_oversized_chunk",
    ),
    (
        "tests.unit.spec.test_search_simple_architecture.TestPromptBudget",
        "test_retrieved_but_no_chunk_fits_returns_no_evidence_without_generation",
    ),
    (
        "tests.unit.spec.test_search_simple_architecture.TestReasoningMode",
        "test_closed_native_thinking_is_stripped_from_answer",
    ),
    (
        "tests.unit.spec.test_search_simple_architecture.TestReasoningMode",
        "test_deep_mode_on_unsupported_profile_returns_explicit_422",
    ),
    (
        "tests.unit.spec.test_search_simple_architecture.TestReasoningMode",
        "test_unclosed_native_thinking_is_never_returned_as_success",
    ),
    (
        "tests.unit.spec.test_search_simple_architecture.TestRetiredProcessRoutes",
        "test_legacy_process_endpoint_is_not_callable",
    ),
    (
        "tests.unit.spec.test_search_simple_architecture.TestSecurityBoundary",
        "test_revoked_collection_access_denied_before_any_side_effect",
    ),
    (
        "tests.unit.spec.test_chain_of_thought_target_architecture.TestReasoningCompanion",
        "test_default_fast_does_not_invoke_legacy_chain_for_complex_question",
    ),
    (
        "tests.unit.spec.test_chain_of_thought_target_architecture.TestReasoningPersistence",
        "test_closed_thinking_not_exposed_or_persisted_in_chat",
    ),
    (
        "tests.unit.spec.test_conversation_target_architecture.TestConversationCompanion",
        "test_requested_deep_mode_chat_rejects_unsupported_profile_before_side_effect",
    ),
    (
        "tests.unit.spec.test_structured_output_removal.TestStructuredRemovalCompanion",
        "test_historical_structured_metadata_not_returned_but_sources_preserved",
    ),
    (
        "tests.unit.spec.test_structured_output_removal.TestStructuredRemovalCompanion",
        "test_legacy_structured_mode_does_not_invoke_separate_generation_path",
    ),
}


def verify_unit_evidence(path: Path) -> None:
    """Reject missing, failed, unexpectedly skipped or under-executed suites."""
    cases = list(ElementTree.parse(path).getroot().iter("testcase"))
    if any(case.find("failure") is not None or case.find("error") is not None for case in cases):
        raise ValueError("JUnit contains failed tests or errors")
    passed = 0
    unexpected = []
    for case in cases:
        skip = case.find("skipped")
        if skip is None:
            passed += 1
        else:
            key = (case.get("classname", ""), case.get("name", ""))
            print(f"Skipped: {key[0]}::{key[1]} ({skip.get('message', '')})")
            if key not in KNOWN_SKIPS:
                unexpected.append(f"{key[0]}::{key[1]}")
    if unexpected:
        raise ValueError(
            f"Unexpected skipped tests (including xfails): {', '.join(unexpected)}. "
            "Investigate; change the allowlist only with explicit reviewer approval."
        )
    if passed < MINIMUM_PASSES:
        raise ValueError(
            f"Expected at least {MINIMUM_PASSES} passing tests, got {passed}. "
            "Investigate missing or skipped tests; any approved test removal must update the baseline explicitly."
        )
    print(f"Verified full-unit evidence: {passed} passed, {len(cases) - passed} known skipped")


if __name__ == "__main__":
    try:
        verify_unit_evidence(Path(sys.argv[1]))
    except (OSError, ElementTree.ParseError, ValueError, IndexError) as exc:
        sys.exit(f"Invalid full-unit test evidence: {exc}")
