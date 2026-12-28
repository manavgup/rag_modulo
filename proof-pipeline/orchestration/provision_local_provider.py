"""Operator-only actual model configuration in the new disposable app database.
No mock user, bearer token, test-auth mode, or external model call.
Run inside exact private backend container only after readiness.
"""
import importlib
import os
import sys

def main():
    for flag in ("SKIP_AUTH","TESTING","DEVELOPMENT_MODE","E2E_MODE"):
        if os.environ.get(flag,"").lower()!="false":
            raise RuntimeError("Authentic app mode required")
    if os.environ.get("RAG_SMOKE_FIXTURE")!="0":
        raise RuntimeError("Fixture mode must be explicitly disabled")
    if os.environ.get("COLLECTIONDB_HOST")!="postgres" or os.environ.get("COLLECTIONDB_NAME")!="rag_proof_oidc647":
        raise RuntimeError("Exact disposable private DB required")
    if any(os.environ.get(k) for k in ("OPENAI_API_KEY","ANTHROPIC_API_KEY","WATSONX_APIKEY")):
        raise RuntimeError("No paid model keys")
    from pydantic import SecretStr
    from sqlalchemy import text
    from rag_solution.file_management.database import SessionLocal
    from rag_solution.schemas.llm_provider_schema import LLMProviderInput
    from rag_solution.schemas.llm_model_schema import LLMModelInput, ModelType
    from rag_solution.services.llm_model_service import LLMModelService
    from rag_solution.services.llm_provider_service import LLMProviderService
    importlib.import_module("main")
    with SessionLocal() as db:
        # Model setup is a prerequisite for genuine first-user defaults.
        # Do not create an application user or manufacture a login/session.
        service=LLMProviderService(db)
        if service.get_all_providers():
            raise RuntimeError("Provider rows already exist; no blind mutation")
        provider=service.create_provider(LLMProviderInput(
            name="openai",base_url="http://generation-server.rag-staging.test:8081/v1",
            api_key=SecretStr("private-local-model-no-external-key"),is_default=True))
        model=LLMModelService(db).create_model(LLMModelInput(
            provider_id=provider.id,model_id="Qwen/Qwen3-1.7B",
            default_model_id="Qwen/Qwen3-1.7B",model_type=ModelType.GENERATION,
            is_default=True,timeout=180))
        if model.model_id!="Qwen/Qwen3-1.7B":
            raise RuntimeError("Provider model setup not verified")
    print("Actual disposable local model provider configured; genuine app login still required.")
if __name__=="__main__":
    try:main()
    except Exception:raise SystemExit("MODEL_CONFIGURATION_BLOCKED: private DB safeguards or actual provider configuration failed") from None
