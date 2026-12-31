"""WatsonX retirement W1: settings UI no longer offers IBM WatsonX."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
FRONTEND_SRC = ROOT / "frontend" / "src"
SETTINGS = FRONTEND_SRC / "components" / "settings" / "LightweightSystemConfiguration.tsx"


def test_settings_ui_has_no_watsonx_option() -> None:
    text = SETTINGS.read_text(encoding="utf-8")
    assert "watsonx" not in text.lower()
    assert "WatsonX" not in text
    assert "OpenAI" in text
    assert "Anthropic" in text


def test_frontend_source_has_no_watsonx() -> None:
    hits: list[str] = []
    for path in FRONTEND_SRC.rglob("*"):
        if path.suffix not in {".ts", ".tsx", ".js", ".jsx"}:
            continue
        if "watsonx" in path.read_text(encoding="utf-8").lower():
            hits.append(str(path.relative_to(ROOT)))
    assert hits == []
