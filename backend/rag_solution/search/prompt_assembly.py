"""Generation prompt assembly with tokenizer-accurate budgeting."""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel

from rag_solution.search.conversation_history import QAPair, select_qa_pairs_for_history
from rag_solution.search.model_profile import GenerationMode, ModelProfile, count_text_tokens, reserved_output_tokens
from rag_solution.search.no_evidence import NO_EVIDENCE_ANSWER
from vectordbs.data_types import QueryResult


@dataclass
class AssembledPrompt:
    prompt_text: str
    selected_chunks: list[QueryResult]
    history_included: list[QAPair]
    no_evidence: bool = False


class PromptTemplateView(BaseModel):
    """Minimal template surface for assembly (system + chunk wrappers)."""

    template_format: str = "EVIDENCE:\n{context}\nQUESTION:\n{question}"


def assemble_generation_prompt(
    *,
    profile: ModelProfile,
    tokenizer: object,
    template: PromptTemplateView,
    original_question: str,
    history_pairs: list[QAPair],
    candidate_chunks: list[QueryResult],
    generation_mode: GenerationMode,
) -> AssembledPrompt:
    profile.validate_budget()
    if not candidate_chunks:
        return AssembledPrompt(
            prompt_text=NO_EVIDENCE_ANSWER, selected_chunks=[], history_included=[], no_evidence=True
        )

    reserved = reserved_output_tokens(profile, generation_mode)
    history_included = select_qa_pairs_for_history(history_pairs, profile, tokenizer)
    history_block = _format_history(history_included)
    overhead_text = template.template_format.format(context="", question=original_question).replace(
        original_question, ""
    )
    fixed = (
        reserved
        + count_text_tokens(tokenizer, history_block)
        + count_text_tokens(tokenizer, original_question)
        + count_text_tokens(tokenizer, overhead_text)
    )
    if profile.context_tokens - fixed <= 0:
        return AssembledPrompt(
            prompt_text=NO_EVIDENCE_ANSWER, selected_chunks=[], history_included=history_included, no_evidence=True
        )

    selected: list[QueryResult] = []
    for chunk in candidate_chunks:
        trial = [*selected, chunk]
        context = _format_chunks(trial)
        prompt = _render_prompt(template, context, history_block, original_question)
        if count_text_tokens(tokenizer, prompt) + reserved <= profile.context_tokens:
            selected = trial
        else:
            break

    if not selected:
        return AssembledPrompt(
            prompt_text=NO_EVIDENCE_ANSWER,
            selected_chunks=[],
            history_included=history_included,
            no_evidence=True,
        )

    context = _format_chunks(selected)
    prompt_text = _render_prompt(template, context, history_block, original_question)
    final_count = count_text_tokens(tokenizer, prompt_text)
    if final_count + reserved > profile.context_tokens:
        return AssembledPrompt(
            prompt_text=NO_EVIDENCE_ANSWER,
            selected_chunks=[],
            history_included=history_included,
            no_evidence=True,
        )
    return AssembledPrompt(
        prompt_text=prompt_text,
        selected_chunks=selected,
        history_included=history_included,
        no_evidence=False,
    )


def _format_history(pairs: list[QAPair]) -> str:
    if not pairs:
        return ""
    return "\n".join(f"User: {p.user}\nAssistant: {p.assistant}" for p in pairs) + "\n"


def _format_chunks(chunks: list[QueryResult]) -> str:
    return "\n\n".join(chunk.chunk.text for chunk in chunks if chunk.chunk and chunk.chunk.text)


def _render_prompt(template: PromptTemplateView, context: str, history: str, question: str) -> str:
    prefix = f"{history}EVIDENCE:\n{context}\nQUESTION:\n" if history else f"EVIDENCE:\n{context}\nQUESTION:\n"
    if "{context}" in template.template_format and "{question}" in template.template_format:
        body = template.template_format.format(context=context, question=question)
        if history:
            return history + body
        return body
    return prefix + question
