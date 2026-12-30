"""Strip native model thinking channels from user-visible answers.

Uses a simple left-to-right scan (not non-greedy regex) so nested blocks,
orphan ``</think>`` (Qwen templates that prefill ``<think>``), and trailing
unclosed opens are handled consistently.
"""

from __future__ import annotations

_OPEN = "<think>"
_CLOSE = "</think>"


def _find_tag(lowered: str, index: int) -> tuple[str | None, int]:
    """Return ('open'|'close'|None, tag_length) at index."""
    if lowered.startswith(_OPEN, index):
        return "open", len(_OPEN)
    if lowered.startswith(_CLOSE, index):
        return "close", len(_CLOSE)
    return None, 1


def thinking_channel_incomplete(text: str) -> bool:
    """True when a thinking region is still open at end of text."""
    lowered = text.lower()
    depth = 0
    i = 0
    while i < len(lowered):
        kind, width = _find_tag(lowered, i)
        if kind == "open":
            depth += 1
            i += width
        elif kind == "close":
            if depth > 0:
                depth -= 1
            # orphan close: treat as closing a prefilled open (depth stays 0)
            i += width
        else:
            i += 1
    return depth > 0


def strip_thinking_channels(text: str) -> str:
    """Remove thinking regions; caller must reject incomplete thinking first.

    Orphan ``</think>`` drops everything before it (template-prefilled open).
    Nested opens are removed as one outer block via depth counting.
    """
    lowered = text.lower()
    out: list[str] = []
    depth = 0
    i = 0
    while i < len(text):
        kind, width = _find_tag(lowered, i)
        if kind == "open":
            depth += 1
            i += width
        elif kind == "close":
            if depth > 0:
                depth -= 1
                i += width
            else:
                # Prefixed thinking (orphan close): discard prior kept text.
                out.clear()
                i += width
        else:
            if depth == 0:
                out.append(text[i])
            i += 1
    return "".join(out).strip()
