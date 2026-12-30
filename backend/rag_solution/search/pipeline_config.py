"""RAG pipeline configuration (#906 §8)."""

from pydantic import BaseModel, ConfigDict, Field

from rag_solution.search.model_profile import GenerationMode, ModelProfile


class RetrieveConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    top_k: int = 40


class RerankConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    top_k: int = 8


class GenerateConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_mode: GenerationMode = GenerationMode.fast


class RagPipelineConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile: ModelProfile
    retrieve: RetrieveConfig = Field(default_factory=RetrieveConfig)
    rerank: RerankConfig | None = Field(default_factory=lambda: RerankConfig())
    generate: GenerateConfig = Field(default_factory=GenerateConfig)

    @classmethod
    def from_profile(cls, profile: ModelProfile) -> "RagPipelineConfig":
        profile.validate_budget()
        return cls(profile=profile)
