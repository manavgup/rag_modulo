"""Plain-text [S1] inline citations."""

import re

from rag_solution.search.response_schema import SourceItem

_CITATION_RE = re.compile(r"\[S(\d+)\]")


def assign_source_ids(sources: list[SourceItem]) -> list[SourceItem]:
    numbered: list[SourceItem] = []
    for index, item in enumerate(sources, start=1):
        numbered.append(item.model_copy(update={"source_id": f"S{index}"}))
    return numbered


def validate_inline_citations(answer: str, sources: list[SourceItem]) -> tuple[str, list[SourceItem]]:
    """Remove unknown [S#] tokens; repeat until stable (nested reconstruction)."""
    valid_ids = {item.source_id for item in sources}
    cleaned = answer
    cited_ids: set[str] = set()

    while True:
        batch: set[str] = set()

        def replacer(match: re.Match[str], *, _batch: set[str] = batch) -> str:
            sid = f"S{match.group(1)}"
            if sid in valid_ids:
                _batch.add(sid)
                return match.group(0)
            return ""

        next_cleaned = _CITATION_RE.sub(replacer, cleaned)
        cited_ids = batch
        if next_cleaned == cleaned:
            break
        cleaned = next_cleaned

    updated = [item.model_copy(update={"cited": item.source_id in cited_ids}) for item in sources]
    return cleaned, updated


def citation_prompt_suffix(sources: list[SourceItem]) -> str:
    if not sources:
        return ""
    lines = [f"[{s.source_id}] {s.document_name}: {s.excerpt[:200]}" for s in sources]
    return "\nCite evidence with [S1] style markers.\n" + "\n".join(lines)
