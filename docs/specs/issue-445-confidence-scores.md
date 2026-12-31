# Issue 445: displayed confidence scores

Status: spec for the fix.

## Problem

Search source cards show a confidence percent from `source.score`.
Cross-encoder rerank currently min-max normalizes the candidate list.
The lowest candidate always becomes `0.0`, so the UI shows **0%** even when that chunk is relevant.

Live before (IBM 2022 annual report, query `What was IBM revenue in 2022?`, `top_k=8`):

| Source | Displayed |
|---|---|
| S1 | 100% |
| S8 | **0%** |

S8 is a real retrieved chunk (`Management System Segment View`). Cosine retrieval without rerank showed 70–77%, never 0%.

## Flow

```mermaid
flowchart LR
  Q[Question] --> R[Retrieve candidates]
  R --> CE[Cross-encoder logits]
  CE --> S[Sigmoid to 0-1]
  S --> UI[Source card percent]
```

## Steps

1. Cross-encoder scores each query/chunk pair and returns a logit.
2. Convert each logit with a sigmoid: `1 / (1 + exp(-logit))`.
3. Keep ranking by that score.
4. UI still renders `Math.round(score * 100)%`.

Sigmoid is monotonic, so order stays the same. A low but real logit stays above 0%. Identical logits stay equal. Ranking does not depend on the min and max of the current candidate list.

## Code

File: `backend/rag_solution/retrieval/reranker.py`, `CrossEncoderReranker.rerank`.

Replace min-max:

```python
normalized_scores = [(float(s) - min_score) / score_range for s in scores]
```

with:

```python
normalized_scores = [_sigmoid(float(s)) for s in scores]
```

```python
def _sigmoid(logit: float) -> float:
    if logit >= 0:
        return 1.0 / (1.0 + math.exp(-logit))
    exp_logit = math.exp(logit)
    return exp_logit / (1.0 + exp_logit)
```

## Acceptance

- Unit: logits `[-4.0, 0.0, 3.0]` become scores strictly between 0 and 1; lowest is not 0; order is preserved.
- Unit: existing rerank tests still pass (order, top_k, empty input).
- Live after: same IBM 2022 query with `top_k=8` shows **no source at 0%**. Record before/after percents.

## Measured

Before (`top_k=8`, min-max): `100, 96, 94, 69, 54, 24, 16, 0`.

After (`top_k=8`, sigmoid): `100, 100, 100, 99.8, 99.5, 97.2, 95.6, 89.2`. Lowest displayed score is 89%, not 0%.
