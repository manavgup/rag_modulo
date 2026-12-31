# Question generation `num_questions` (#472)

Canonical issue: [#472](https://github.com/manavgup/rag_modulo/issues/472). Closed duplicate: [#519](https://github.com/manavgup/rag_modulo/issues/519).

## Goal

Generating suggested questions for a collection succeeds and returns the configured number. Chain-of-Thought (CoT) generation uses the same default question template as standard generation.

## What is broken

The default `QUESTION_GENERATION` template is:

```
{context}

Generate {num_questions} specific questions that can be answered using only the information provided above.
```

Standard generation supplies `num_questions`. CoT generation does not. Template formatting then raises `Missing required variable: 'num_questions'`. Each CoT template call is caught and logged, so CoT produces 0 questions.

Verified on current `main` in `backend/rag_solution/services/question_service.py`:

- Standard path: `standard_variables = {"num_questions": str(questions_per_chunk)}`
- CoT path: `variables = {"context": full_context, "instruction": cot_prompt}` — no `num_questions`

## Flow

```mermaid
flowchart TD
  A[Upload document to collection] --> B[Ingest chunks]
  B --> C[QuestionService.suggest_questions]
  C --> D[Standard generate_text per chunk]
  D --> E["variables: num_questions"]
  E --> F[Default template formats]
  C --> G[CoT generate_text on combined chunks]
  G --> H["variables: context + instruction"]
  H --> I{num_questions present?}
  I -->|no, current main| J[Missing required variable]
  J --> K[CoT questions = 0]
  I -->|yes, this fix| L[CoT template formats]
  L --> M[Rank and store up to configured count]
  F --> M
```

## Steps

1. Collection processing calls `QuestionService.suggest_questions(...)`.
2. `_generate_questions_from_texts` asks the provider for standard questions and passes `num_questions`.
3. If there is more than one combined chunk, `_generate_cot_questions` asks the same provider with the same user template.
4. OpenAI/Anthropic `_format_prompt` fills `context` from the chunk when needed, then `PromptTemplateService.format_prompt_with_template` requires every `{variable}` in the template.
5. Fix: CoT variables include `num_questions`, using the same per-call count already computed for the local CoT instruction (`max(1, cot_count // len(cot_templates))`).
6. `_process_generated_questions` ranks, deduplicates, and returns at most the configured number (`num_questions` or `max_questions_per_collection`, default 15).

## Code

```python
# question_service.py _generate_cot_questions
cot_questions_per_call = max(1, cot_count // len(cot_templates))
cot_prompt = cot_template.format(num_questions=cot_questions_per_call)
variables = {
    "context": full_context,
    "instruction": cot_prompt,
    "num_questions": str(cot_questions_per_call),
}
```

Call chain: `CollectionService._generate_collection_questions` → `QuestionService.suggest_questions` → `_generate_questions_from_texts` → `_generate_cot_questions` → `provider.generate_text(..., template=user_question_template, variables=...)`.

## Acceptance

- CoT generation with the real default question template no longer raises `Missing required variable: 'num_questions'`.
- Generating suggested questions for a collection succeeds.
- The stored/returned list length equals the configured number when the generator produces enough valid questions.
- Real running app: upload a document, open the collection, expand Suggested Questions, see generated questions. No WatsonX.
