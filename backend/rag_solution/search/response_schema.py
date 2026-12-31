"""Unified search response schema (#906 §10)."""

from pydantic import UUID4, BaseModel, ConfigDict, Field

from rag_solution.search.model_profile import GenerationMode


class SourceBBox(BaseModel):
    model_config = ConfigDict(extra="forbid")

    l: float  # noqa: E741
    t: float
    r: float
    b: float
    coord_origin: str | None = "BOTTOMLEFT"


class SourceLocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_no: int
    char_start: int | None = None
    char_end: int | None = None
    bbox: SourceBBox | None = None


class SourceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str
    document_name: str
    excerpt: str
    page_number: int | None = None
    page_numbers: list[int] | None = None
    locations: list[SourceLocation] | None = None
    original_document_name: str | None = None
    section_title: str | None = None
    headings: list[str] | None = None
    chunk_id: str
    document_id: UUID4
    score: float
    cited: bool = False


class ChunkProvenanceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_id: str
    document_id: UUID4
    used_in_prompt: bool = True
    score: float | None = None


class SearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str
    sources: list[SourceItem] = Field(default_factory=list)
    chunk_provenance: list[ChunkProvenanceItem] = Field(default_factory=list)
    rewritten_question: str | None = None
    generation_mode: GenerationMode = GenerationMode.fast
    execution_time: float | None = None
