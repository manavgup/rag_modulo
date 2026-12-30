"""INV-10/11: nested citation tokens stabilize; unknown citations dropped."""

from __future__ import annotations

from uuid import uuid4

import pytest

from rag_solution.search.inline_citations import validate_inline_citations
from rag_solution.search.response_schema import SourceItem

pytestmark = pytest.mark.unit


def test_inv10_11_inline_citations_stable_and_drop_unknown() -> None:
    s1 = SourceItem(
        source_id="S1",
        document_name="ibm.pdf",
        excerpt="rev",
        chunk_id="c1",
        document_id=uuid4(),
        score=0.9,
    )
    cleaned_a, updated_a = validate_inline_citations("See [S[S99]99].", [s1])
    assert "[S99]" not in cleaned_a
    assert updated_a[0].cited is False

    cleaned_b1, updated_b1 = validate_inline_citations("See [S[S99]1].", [s1])
    cleaned_b2, updated_b2 = validate_inline_citations(cleaned_b1, updated_b1)
    assert cleaned_b1 == cleaned_b2
    assert updated_b1[0].cited == updated_b2[0].cited
    assert "[S1]" in cleaned_b1
    assert updated_b1[0].cited is True