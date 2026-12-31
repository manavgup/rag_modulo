"""Require full-unit execution to match the audited main baseline.

Baseline: main d0bff4b, Unit Tests run 52007181611 (2026-12-26):
2316 passing tests, 21 existing skips, coverage 10702/20777 (51.51%).
The coverage floor is enforced by pytest-cov in 04-pytest.yml (#689/#690).
A new skip or xfail requires explicit review; neither counts as a passing test.
"""

import sys
from pathlib import Path
from xml.etree import ElementTree

MINIMUM_PASSES = 2346
DEPRECATION = "tests.unit.services.test_conversation_service_deprecation"
PERFORMANCE = "tests.unit.services.test_conversation_service_performance"
ARCHITECTURE_COMPOSITION = "tests.unit.architecture.test_service_composition"
ARCHITECTURE_FACTORY = "tests.unit.architecture.test_provider_factory"
ARCHITECTURE_STORE = "tests.unit.architecture.test_config_store"
ARCHITECTURE_DEAD = "tests.unit.architecture.test_dead_services"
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
    (ARCHITECTURE_COMPOSITION, "test_services_do_not_construct_services"),
    (ARCHITECTURE_FACTORY, "test_llm_provider_factory_constructed_once_at_startup"),
    (ARCHITECTURE_STORE, "test_config_cache_module_removed"),
    (ARCHITECTURE_DEAD, "test_dead_services_deleted"),
}
XFAIL_DIR = Path(__file__).resolve().parent / "unit_known_xfails"


def load_known_xfails() -> dict[tuple[str, str], str]:
    """Load strict expected failures keyed by test id and linked bug issue."""
    known: dict[tuple[str, str], str] = {}
    if not XFAIL_DIR.is_dir():
        return known
    for path in sorted(XFAIL_DIR.glob("*.txt")):
        for raw in path.read_text().splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            test_id, issue = line.split()
            classname, name = test_id.split("::", 1)
            known[(classname, name)] = issue
    return known


def verify_unit_evidence(path: Path) -> None:
    """Reject missing, failed, unexpectedly skipped or under-executed suites."""
    cases = list(ElementTree.parse(path).getroot().iter("testcase"))
    if any(case.find("failure") is not None or case.find("error") is not None for case in cases):
        raise ValueError("JUnit contains failed tests or errors")
    known_xfails = load_known_xfails()
    passed = 0
    unexpected = []
    for case in cases:
        skip = case.find("skipped")
        if skip is None:
            passed += 1
        else:
            key = (case.get("classname", ""), case.get("name", ""))
            message = skip.get("message", "") or ""
            print(f"Skipped: {key[0]}::{key[1]} ({message})")
            issue = known_xfails.get(key)
            allowed_xfail = issue is not None and skip.get("type") == "pytest.xfail" and issue in message
            if key not in KNOWN_SKIPS and not allowed_xfail:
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
