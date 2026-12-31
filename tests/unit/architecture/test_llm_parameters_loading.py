"""Epic #1051 item 2: LLMParameters.user is not loaded with selectin."""

import pytest
from sqlalchemy.orm import class_mapper

from rag_solution.models.llm_parameters import LLMParameters

pytestmark = pytest.mark.unit


def test_llm_parameters_user_is_not_selectin() -> None:
    lazy = class_mapper(LLMParameters).relationships["user"].lazy
    assert lazy != "selectin", lazy
