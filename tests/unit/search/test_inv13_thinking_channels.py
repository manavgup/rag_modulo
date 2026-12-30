"""INV-13: thinking-channel scan handles orphan, nested, and trailing tags."""

from __future__ import annotations

import pytest

from rag_solution.search.thinking_channels import strip_thinking_channels, thinking_channel_incomplete

pytestmark = pytest.mark.unit


def test_inv13_thinking_channels_orphan_nested_and_trailing() -> None:
    t_a = "<think>ok</think> answer <think>unclosed secret"
    assert thinking_channel_incomplete(t_a) is True

    t_b = "<think>outer <think>inner</think> secret</think> answer"
    assert thinking_channel_incomplete(t_b) is False
    assert strip_thinking_channels(t_b) == "answer"
    assert "secret" not in strip_thinking_channels(t_b)

    t_c = "secret reasoning</think> final answer"
    assert thinking_channel_incomplete(t_c) is False
    assert strip_thinking_channels(t_c) == "final answer"
