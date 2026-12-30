"""Test that environment variables are loaded correctly."""

import os

import pytest


@pytest.mark.unit
def test_env_vars_loaded():
    """Verify critical environment variables are loaded from .env file."""
    # These should be loaded from ../.env via pytest-env
    assert os.getenv("VECTOR_DB") == "milvus", f"VECTOR_DB={os.getenv('VECTOR_DB')}"
    assert os.getenv("MILVUS_HOST") == "milvus-standalone", (
        f"MILVUS_HOST={os.getenv('MILVUS_HOST')} (expected: milvus-standalone)"
    )
    assert os.getenv("MILVUS_PORT") == "19530", f"MILVUS_PORT={os.getenv('MILVUS_PORT')}"

    # Embedding model and endpoint are now configured independently of generation.

    print("\n✅ Environment variables loaded correctly:")
    print(f"  VECTOR_DB: {os.getenv('VECTOR_DB')}")
    print(f"  MILVUS_HOST: {os.getenv('MILVUS_HOST')}")
    print(f"  MILVUS_PORT: {os.getenv('MILVUS_PORT')}")
