"""Upload question generation must use the configured provider, not WatsonX."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
DOC_UTILS = ROOT / "backend" / "rag_solution" / "doc_utils.py"
COLLECTION_SERVICE = ROOT / "backend" / "rag_solution" / "services" / "collection_service.py"


def test_doc_utils_does_not_hardcode_watsonx_provider() -> None:
    text = DOC_UTILS.read_text(encoding="utf-8")
    assert 'get_provider("watsonx")' not in text
    assert "settings.llm_provider" in text


def test_collection_question_generation_uses_configured_provider() -> None:
    text = COLLECTION_SERVICE.read_text(encoding="utf-8")
    start = text.index("async def _generate_collection_questions")
    body = text[start : start + 1800]
    assert "self.settings.llm_provider" in body
    assert "watsonx" not in body.lower()


def test_doc_utils_embeddings_request_configured_provider() -> None:
    from rag_solution.doc_utils import _get_embeddings_for_doc_utils

    settings = MagicMock()
    settings.llm_provider = "openai"
    factory = MagicMock()
    provider = MagicMock()
    provider.get_embeddings.return_value = [[0.1, 0.2]]
    factory.get_provider.return_value = provider

    with (
        patch("core.config.get_settings", return_value=settings),
        patch("rag_solution.file_management.database.create_session_factory") as session_factory,
        patch("rag_solution.generation.providers.factory.LLMProviderFactory", return_value=factory),
    ):
        session_factory.return_value.return_value = MagicMock()
        result = _get_embeddings_for_doc_utils("Atlas revenue")

    factory.get_provider.assert_called_once_with("openai")
    assert result == [[0.1, 0.2]]
