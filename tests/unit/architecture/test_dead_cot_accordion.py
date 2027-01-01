"""Dead-code removal: ChainOfThoughtAccordion is not imported by the search UI."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
ACCORDION = ROOT / "frontend" / "src" / "components" / "search" / "ChainOfThoughtAccordion.tsx"
FRONTEND_SRC = ROOT / "frontend" / "src"


def test_chain_of_thought_accordion_removed() -> None:
    assert not ACCORDION.exists()


def test_frontend_does_not_import_chain_of_thought_accordion() -> None:
    hits: list[str] = []
    for path in FRONTEND_SRC.rglob("*"):
        if path.suffix not in {".ts", ".tsx", ".js", ".jsx"}:
            continue
        if "ChainOfThoughtAccordion" in path.read_text(encoding="utf-8"):
            hits.append(str(path.relative_to(ROOT)))
    assert hits == []
