"""Strip native model thinking channels from user-visible answers."""

from __future__ import annotations

import re

_THINKING_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_THINKING_OPEN = re.compile(r"<think>", re.IGNORECASE)
_THINKING_CLOSE = re.compile(r"</think>", re.IGNORECASE)


def thinking_channel_incomplete(text: str) -> bool:
    """True when a thinking open tag is not closed before end of text."""
    return _THINKING_OPEN.search(text) is not None and _THINKING_CLOSE.search(text) is None


def strip_thinking_channels(text: str) -> str:
    """Remove closed thinking blocks; caller must reject incomplete thinking first."""
    return _THINKING_BLOCK.sub("", text).strip()
