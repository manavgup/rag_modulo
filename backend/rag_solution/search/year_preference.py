"""Prefer chunks from the fiscal year named in the question."""

from __future__ import annotations

import re

from vectordbs.data_types import QueryResult

_YEAR = re.compile(r"\b((?:19|20)\d{2})\b")


def prefer_query_year(
    question: str,
    results: list[QueryResult],
    filename_by_document_id: dict[str, str],
) -> list[QueryResult]:
    """Drop chunks whose source filename names a different year than the question.

    No-op when the question names zero years or more than one year.
    """
    years = set(_YEAR.findall(question or ""))
    if len(years) != 1:
        return results

    year = next(iter(years))
    kept: list[QueryResult] = []
    for result in results:
        document_id = None
        if result.chunk and result.chunk.document_id:
            document_id = result.chunk.document_id
        elif result.document_id:
            document_id = result.document_id
        filename = filename_by_document_id.get(str(document_id), "") if document_id else ""
        file_years = set(_YEAR.findall(filename))
        if not file_years or year in file_years:
            kept.append(result)
    return kept if kept else results
