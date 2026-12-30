"""Generation prompt assembly with tokenizer-accurate budgeting."""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel

from rag_solution.search.conversation_history import QAPair, select_qa_pairs_for_history
from rag_solution.search.model_profile import GenerationMode, ModelProfile, count_text_tokens, reserved_output_tokens
from rag_solution.search.no_evidence import NO_EVIDENCE_ANSWER
from rag_solution.search.response_schema import SourceItem
from rag_solution.search.source_builder import build_sources_from_chunks
from vectordbs.data_types import DocumentMetadata, QueryResult


@dataclass
class AssembledPrompt:
    prompt_text: str
    selected_chunks: list[QueryResult]
    history_included: list[QAPair]
    sources: list[SourceItem]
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
    document_metadata: list[DocumentMetadata] | None = None,
) -> AssembledPrompt:
    profile.validate_budget()
    if not candidate_chunks:
        return AssembledPrompt(
            prompt_text=NO_EVIDENCE_ANSWER,
            selected_chunks=[],
            history_included=[],
            sources=[],
            no_evidence=True,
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
            prompt_text=NO_EVIDENCE_ANSWER,
            selected_chunks=[],
            history_included=history_included,
            sources=[],
            no_evidence=True,
        )

    # Only chunks with non-empty text are evidence; assign IDs once from this list.
    usable_candidates = [c for c in candidate_chunks if c.chunk and (c.chunk.text or "").strip()]
    selected: list[QueryResult] = []
    for chunk in usable_candidates:
        trial = [*selected, chunk]
        prompt = _build_prompt_text(
            template=template,
            history_block=history_block,
            question=original_question,
            chunks=trial,
            document_metadata=document_metadata or [],
        )
        if count_text_tokens(tokenizer, prompt) + reserved <= profile.context_tokens:
            selected = trial
        else:
            break

    if not selected:
        return AssembledPrompt(
            prompt_text=NO_EVIDENCE_ANSWER,
            selected_chunks=[],
            history_included=history_included,
            sources=[],
            no_evidence=True,
        )

    sources, _ = build_sources_from_chunks(selected, document_metadata or [])
    prompt_text = _build_prompt_text(
        template=template,
        history_block=history_block,
        question=original_question,
        chunks=selected,
        document_metadata=document_metadata or [],
        sources=sources,
    )
    final_count = count_text_tokens(tokenizer, prompt_text)
    if final_count + reserved > profile.context_tokens:
        return AssembledPrompt(
            prompt_text=NO_EVIDENCE_ANSWER,
            selected_chunks=[],
            history_included=history_included,
            sources=[],
            no_evidence=True,
        )
    return AssembledPrompt(
        prompt_text=prompt_text,
        selected_chunks=selected,
        history_included=history_included,
        sources=sources,
        no_evidence=False,
    )


def _format_history(pairs: list[QAPair]) -> str:
    if not pairs:
        return ""
    return "\n".join(f"User: {p.user}\nAssistant: {p.assistant}" for p in pairs) + "\n"


def _format_chunks_with_labels(chunks: list[QueryResult], sources: list[SourceItem]) -> str:
    """Format evidence from the same ordered list used to build ``sources``."""
    if len(chunks) != len(sources):
        raise ValueError("sources and chunks must be built from the same list")
    labeled: list[str] = []
    for chunk, source in zip(chunks, sources, strict=True):
        text = chunk.chunk.text if chunk.chunk else ""
        labeled.append(f"[{source.source_id}] {text}")
    return "\n\n".join(labeled)


def _format_chunks(chunks: list[QueryResult]) -> str:
    return "\n\n".join(chunk.chunk.text for chunk in chunks if chunk.chunk and chunk.chunk.text)


def _build_prompt_text(
    *,
    template: PromptTemplateView,
    history_block: str,
    question: str,
    chunks: list[QueryResult],
    document_metadata: list[DocumentMetadata],
    sources: list[SourceItem] | None = None,
) -> str:
    if sources is None:
        sources, _ = build_sources_from_chunks(chunks, document_metadata)
    context = _format_chunks_with_labels(chunks, sources)
    if sources:
        context = f"{context}\nCite evidence with [S1] style markers."
    if "{context}" in template.template_format and "{question}" in template.template_format:
        body = template.template_format.format(context=context, question=question)
    else:
        body = f"EVIDENCE:\n{context}\nQUESTION:\n{question}"
    if history_block:
        return f"{history_block}{body}"
    return body


def _render_prompt(template: PromptTemplateView, context: str, history: str, question: str) -> str:
    prefix = f"{history}EVIDENCE:\n{context}\nQUESTION:\n" if history else f"EVIDENCE:\n{context}\nQUESTION:\n"
    if "{context}" in template.template_format and "{question}" in template.template_format:
        body = template.template_format.format(context=context, question=question)
        if history:
            return history + body
        return body
    return prefix + question
