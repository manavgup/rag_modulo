"""Tests for prompt template context selection indices."""

from __future__ import annotations

from unittest.mock import Mock
from uuid import uuid4

import pytest

from rag_solution.services.prompt_template_service import PromptTemplateService


@pytest.mark.unit
def test_get_context_selection_indices_respects_max_chunks() -> None:
    service = PromptTemplateService(db=Mock())
    service.repository = Mock()
    service.repository.get_by_id.return_value = Mock(context_strategy={"max_chunks": 2})
    assert service.get_context_selection_indices(uuid4(), 5) == [0, 1]


@pytest.mark.unit
def test_get_context_selection_indices_without_strategy() -> None:
    service = PromptTemplateService(db=Mock())
    service.repository = Mock()
    service.repository.get_by_id.return_value = Mock(context_strategy=None)
    assert service.get_context_selection_indices(uuid4(), 3) == [0, 1, 2]
