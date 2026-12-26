"""Reject missing, empty, all-skipped or failing pytest JUnit evidence."""

import sys
from pathlib import Path
from xml.etree import ElementTree


def verify_junit(path: Path) -> None:
    """Require at least one executed, passing test and no failures/errors."""
    root = ElementTree.parse(path).getroot()
    cases = list(root.iter("testcase"))
    if any(
        case.find("failure") is not None or case.find("error") is not None
        for case in cases
    ):
        raise ValueError("JUnit contains failed tests or errors")
    passed = sum(case.find("skipped") is None for case in cases)
    if not passed:
        raise ValueError("JUnit contains no executed passing tests")
    print(f"Verified JUnit evidence: {passed} passed, {len(cases) - passed} skipped")


if __name__ == "__main__":
    try:
        verify_junit(Path(sys.argv[1]))
    except (OSError, ElementTree.ParseError, ValueError, IndexError) as exc:
        sys.exit(f"Invalid required test evidence: {exc}")
