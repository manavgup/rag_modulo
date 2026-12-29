"""Local embedding profile tests: one embedding path and fail-closed Milvus routing."""

import json
import logging
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest
from openai import APIConnectionError, OpenAI

from core.config import Settings
from core.custom_exceptions import LLMProviderError
from rag_solution.data_ingestion.ingestion import DocumentStore
from vectordbs.data_types import CollectionConfig, Document, DocumentChunk, EmbeddedChunk, VectorSearchRequest
from vectordbs.error_types import CollectionError, DocumentError, VectorStoreError
from vectordbs.milvus_store import MilvusStore
from vectordbs.utils.embeddings import get_embeddings_for_vector_store, get_local_embedding_profile

pytestmark = pytest.mark.unit

MODEL = "Qwen/Qwen3-Embedding-0.6B"
ENDPOINT = "http://embedding-server:8080/v1"
DIMS = 1024


def _settings(**kwargs: object) -> Settings:
    return Settings(
        **{
            "EMBEDDING_PROVIDER": "openai-compatible",
            "EMBEDDING_BASE_URL": ENDPOINT,
            "EMBEDDING_MODEL": MODEL,
            "EMBEDDING_DIM": DIMS,
            "VECTOR_DB": "milvus",
            **kwargs,
        }
    )


def _response(vectors: list[list[float]], model: str = MODEL, indices: list[int] | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        model=model,
        data=[
            SimpleNamespace(index=index, embedding=vector)
            for index, vector in zip(indices if indices is not None else range(len(vectors)), vectors, strict=True)
        ],
    )


def _store(settings: Settings) -> MilvusStore:
    with patch("vectordbs.milvus_store.connections"):
        return MilvusStore(settings)


def test_explicit_profile_selects_local_sdk_no_legacy_database() -> None:
    settings = _settings()
    client = MagicMock()
    client.return_value.__enter__.return_value.embeddings.create.return_value = _response([[0.25] * DIMS])
    with (
        patch("vectordbs.utils.embeddings.OpenAI", client, create=True),
        patch("vectordbs.utils.embeddings.create_session_factory", side_effect=AssertionError("legacy database used")),
    ):
        vectors = get_embeddings_for_vector_store("test", settings)
    assert len(vectors) == 1 and len(vectors[0]) == DIMS
    assert client.call_args.kwargs["base_url"] == ENDPOINT
    client.return_value.__enter__.return_value.embeddings.create.assert_called_once_with(model=MODEL, input=["test"])


def test_new_milvus_description_stamps_profile_without_plain_endpoint() -> None:
    store = _store(_settings())
    cfg = CollectionConfig(collection_name="profile_collection", dimension=DIMS, description="Existing user text")
    with (
        patch("vectordbs.milvus_store.utility.list_collections", return_value=[]),
        patch("vectordbs.milvus_store.CollectionSchema") as schema,
        patch("vectordbs.milvus_store.Collection"),
    ):
        assert store._create_collection_impl(cfg)["status"] == "created"
    description = schema.call_args.kwargs["description"]
    assert description.startswith("Existing user text")
    assert "[rag-modulo-embedding-profile:v1:" in description
    assert ENDPOINT not in description and MODEL not in description


def test_local_search_refuses_old_unmarked_collection_before_network() -> None:
    store = _store(_settings())
    collection = MagicMock()
    collection.schema.description = "Legacy collection"
    with (
        patch.object(store, "_get_collection", return_value=collection),
        patch("vectordbs.milvus_store.get_embeddings_for_vector_store") as embed,
        pytest.raises(VectorStoreError, match="reindex"),
    ):
        store._search_impl(VectorSearchRequest(query_text="question", collection_id="legacy"))
    embed.assert_not_called()
    collection.search.assert_not_called()


def test_local_insert_refuses_old_unmarked_collection() -> None:
    store = _store(_settings())
    collection = MagicMock()
    collection.schema.description = "Legacy collection"
    chunk = EmbeddedChunk(chunk_id="chunk", text="text", embeddings=[0.1] * DIMS, document_id="doc")
    with (
        patch.object(store, "_get_collection", return_value=collection),
        pytest.raises(DocumentError, match="reindex"),
    ):
        store._add_documents_impl("legacy", [chunk])
    collection.insert.assert_not_called()


def test_ingestion_and_text_query_use_same_configured_endpoint_and_model() -> None:
    settings = _settings()
    store = _store(settings)
    document = Document(
        document_id="doc", chunks=[DocumentChunk(document_id="doc", chunk_id="chunk", text="Atlas revenue")]
    )
    ingestion = DocumentStore(store, "profile", settings)
    cfg = CollectionConfig(collection_name="profile", dimension=DIMS)
    with (
        patch("vectordbs.milvus_store.utility.list_collections", return_value=[]),
        patch("vectordbs.milvus_store.CollectionSchema") as schema,
        patch("vectordbs.milvus_store.Collection"),
    ):
        store._create_collection_impl(cfg)
    collection = MagicMock()
    collection.schema.description = schema.call_args.kwargs["description"]
    collection.schema.fields = [SimpleNamespace(name="embedding", params={"dim": DIMS})]
    client = MagicMock()
    client.return_value.__enter__.return_value.embeddings.create.side_effect = [
        _response([[0.2] * DIMS]),
        _response([[0.3] * DIMS]),
    ]
    with (
        patch("vectordbs.utils.embeddings.OpenAI", client, create=True),
        patch("vectordbs.utils.embeddings.create_session_factory", side_effect=AssertionError("legacy database used")),
        patch.object(
            ingestion, "_get_embedding_provider", side_effect=AssertionError("legacy ingestion provider"), create=True
        ),
        patch.object(store, "_get_collection", return_value=collection),
        patch.object(store, "_process_search_results", return_value=[]),
    ):
        ingestion._embed_documents_batch([document])
        store.retrieve_documents("What revenue?", "profile", 3)
    assert document.chunks[0].embeddings == [0.2] * DIMS
    assert [call.kwargs for call in client.return_value.__enter__.return_value.embeddings.create.call_args_list] == [
        {"model": MODEL, "input": ["Atlas revenue"]},
        {"model": MODEL, "input": ["What revenue?"]},
    ]
    assert all(call.kwargs["base_url"] == ENDPOINT for call in client.call_args_list)
    collection.search.assert_called_once()
    assert collection.search.call_args.kwargs["data"] == [[0.3] * DIMS]


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "ftp://example.test/v1",
        "https://user:secret@example.test/v1",
        "http://x/v1?token=bad",
        "http://x/v1#fragment",
        "http://x:99999/v1",
        "http://x/y z",
    ],
)
def test_reject_invalid_or_credential_bearing_endpoint(url: str | None) -> None:
    with (
        patch("vectordbs.utils.embeddings.OpenAI") as client,
        pytest.raises(ValueError, match="EMBEDDING_BASE_URL") as failure,
    ):
        get_embeddings_for_vector_store("text", _settings(EMBEDDING_BASE_URL=url))
    client.assert_not_called()
    assert "user:secret" not in str(failure.value) and "token=bad" not in str(failure.value)


def test_local_provider_rejects_other_vector_store_and_override() -> None:
    with patch("vectordbs.utils.embeddings.OpenAI") as client:
        with pytest.raises(ValueError, match="Milvus"):
            get_embeddings_for_vector_store("text", _settings(VECTOR_DB="pinecone"))
        with pytest.raises(ValueError, match="override conflicts"):
            get_embeddings_for_vector_store("text", _settings(), provider_name="watsonx")
    client.assert_not_called()


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (_response([[0.1] * DIMS], model="wrong-model"), "response model"),
        (_response([[0.1] * DIMS]), "count mismatch"),
        (_response([[0.1] * DIMS, [0.2] * DIMS], indices=[0, 0]), "duplicate input indexes"),
        (_response([[0.1] * DIMS, [0.2] * DIMS], indices=[0, 2]), "invalid or duplicate input indexes"),
        (_response([[0.1] * (DIMS - 1), [0.2] * DIMS]), "dimension mismatch"),
        (_response([[float("nan")] * DIMS, [0.2] * DIMS]), "non-finite"),
        (_response([[float("inf")] * DIMS, [0.2] * DIMS]), "non-finite"),
        (_response([[0.0] * DIMS, [0.2] * DIMS]), "zero vector"),
    ],
)
def test_reject_invalid_embedding_response(response: SimpleNamespace, reason: str) -> None:
    with patch("vectordbs.utils.embeddings.OpenAI") as client:
        client.return_value.__enter__.return_value.embeddings.create.return_value = response
        with pytest.raises(ValueError, match=reason):
            get_embeddings_for_vector_store(["one", "two"], _settings())


def test_reorder_returned_vectors_by_input_index() -> None:
    first, second = [0.1] * DIMS, [0.2] * DIMS
    with patch("vectordbs.utils.embeddings.OpenAI") as client:
        client.return_value.__enter__.return_value.embeddings.create.return_value = _response(
            [second, first], indices=[1, 0]
        )
        assert get_embeddings_for_vector_store(["first", "second"], _settings()) == [first, second]


def test_configurable_4096_profile_without_downloading_eight_billion_weights() -> None:
    model = "Qwen/Qwen3-Embedding-8B"
    settings = _settings(EMBEDDING_MODEL=model, EMBEDDING_DIM=4096)
    with patch("vectordbs.utils.embeddings.OpenAI") as client:
        client.return_value.__enter__.return_value.embeddings.create.return_value = _response(
            [[0.25] * 4096], model=model
        )
        assert len(get_embeddings_for_vector_store("text", settings)[0]) == 4096
        client.return_value.__enter__.return_value.embeddings.create.assert_called_once_with(
            model=model, input=["text"]
        )


def _marked_collection(store: MilvusStore, dimension: int = DIMS) -> MagicMock:
    description = store._embedding_collection_description("Original text")
    collection = MagicMock()
    collection.schema.description = description
    collection.schema.fields = [SimpleNamespace(name="embedding", params={"dim": dimension})]
    return collection


@pytest.mark.parametrize(
    "overrides", [{"EMBEDDING_MODEL": "other"}, {"EMBEDDING_BASE_URL": "http://other/v1"}, {"EMBEDDING_DIM": 4096}]
)
def test_refuse_same_or_different_dimension_mismatched_profile(overrides: dict[str, object]) -> None:
    collection = _marked_collection(_store(_settings()))
    other = _store(_settings(**overrides))
    with (
        patch.object(other, "_get_collection", return_value=collection),
        patch("vectordbs.milvus_store.get_embeddings_for_vector_store") as embed,
        pytest.raises(VectorStoreError, match=r"profile mismatch.*reindex"),
    ):
        other._search_impl(VectorSearchRequest(query_text="query", collection_id="old"))
    embed.assert_not_called()
    collection.search.assert_not_called()


def test_existing_unmarked_creation_refuses_without_updating_or_dropping() -> None:
    store = _store(_settings())
    collection = MagicMock()
    collection.schema.description = "Legacy collection"
    config = CollectionConfig(collection_name="legacy", dimension=DIMS)
    with (
        patch("vectordbs.milvus_store.utility.list_collections", return_value=["legacy"]),
        patch("vectordbs.milvus_store.utility.drop_collection") as drop,
        patch("vectordbs.milvus_store.Collection") as create,
        patch.object(store, "_get_collection", return_value=collection),
        pytest.raises(CollectionError, match="reindex"),
    ):
        store._create_collection_impl(config)
    drop.assert_not_called()
    create.assert_not_called()


def test_marked_local_collection_refuses_default_legacy_search_before_provider() -> None:
    collection = _marked_collection(_store(_settings()))
    legacy = _store(Settings(EMBEDDING_PROVIDER="openai", EMBEDDING_DIM=DIMS))
    with (
        patch.object(legacy, "_get_collection", return_value=collection),
        patch("vectordbs.milvus_store.get_embeddings_for_vector_store") as embed,
        pytest.raises(ValueError, match=r"profile mismatch.*reindex"),
    ):
        legacy.retrieve_documents("query", "local")
    embed.assert_not_called()
    collection.search.assert_not_called()


def test_matching_profile_requires_actual_schema_dimension() -> None:
    store = _store(_settings())
    collection = _marked_collection(store, dimension=2048)
    with (
        patch.object(store, "_get_collection", return_value=collection),
        patch("vectordbs.milvus_store.get_embeddings_for_vector_store") as embed,
        pytest.raises(VectorStoreError, match=r"dimension mismatch.*reindex"),
    ):
        store._search_impl(VectorSearchRequest(query_text="query", collection_id="local"))
    embed.assert_not_called()


def test_matching_profile_refuses_unverified_precomputed_query_vectors() -> None:
    store = _store(_settings())
    collection = _marked_collection(store)
    with (
        patch.object(store, "_get_collection", return_value=collection),
        pytest.raises(VectorStoreError, match="no verified local embedding provenance"),
    ):
        store._search_impl(VectorSearchRequest(query_vector=[0.4] * DIMS, collection_id="local"))
    collection.search.assert_not_called()


def test_matching_profile_checks_vectors_before_insert() -> None:
    store = _store(_settings())
    collection = _marked_collection(store)
    chunk = EmbeddedChunk(chunk_id="chunk", text="text", embeddings=[0.1] * (DIMS - 1), document_id="doc")
    with (
        patch.object(store, "_get_collection", return_value=collection),
        pytest.raises(DocumentError, match="dimension mismatch"),
    ):
        store._add_documents_impl("local", [chunk])
    collection.insert.assert_not_called()


def test_local_transport_disables_proxy_redirects_and_keeps_endpoint_out_of_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    with (
        patch("vectordbs.utils.embeddings.httpx.Client") as transport,
        patch("vectordbs.utils.embeddings.OpenAI") as client,
    ):

        def observed_response(**kwargs: object) -> SimpleNamespace:
            logging.getLogger("httpx").info("HTTP Request: %s", ENDPOINT)
            return _response([[0.2] * DIMS])

        client.return_value.__enter__.return_value.embeddings.create.side_effect = observed_response
        assert len(get_embeddings_for_vector_store("text", _settings())[0]) == DIMS
        transport.assert_called_once_with(trust_env=False, follow_redirects=False, timeout=60.0)
        assert ENDPOINT not in caplog.text
        assert "Local embedding request completed" in caplog.text
    logging.getLogger("httpx").info("Outside embedding request")
    assert "Outside embedding request" in caplog.text


def test_connection_failure_does_not_disclose_server_url_or_key() -> None:
    request = httpx.Request("POST", ENDPOINT)
    secret = "local-test-credential"
    with patch("vectordbs.utils.embeddings.OpenAI") as client:
        client.return_value.__enter__.return_value.embeddings.create.side_effect = APIConnectionError(
            message=f"Endpoint {ENDPOINT} with token {secret}", request=request
        )
        with pytest.raises(LLMProviderError, match="APIConnectionError") as info:
            get_embeddings_for_vector_store("text", _settings(EMBEDDING_API_KEY=secret))
        assert client.call_args.kwargs["api_key"] == secret
        assert ENDPOINT not in str(info.value) and secret not in str(info.value)


def test_ingestion_refuses_legacy_local_mismatch_before_embedding_call() -> None:
    configured = _store(_settings())
    collection = _marked_collection(configured)
    legacy = _store(Settings(EMBEDDING_PROVIDER="openai", EMBEDDING_DIM=DIMS))
    document = Document(document_id="doc", chunks=[DocumentChunk(text="text", chunk_id="chunk")])
    ingestion = DocumentStore(legacy, "local", legacy.settings)
    with (
        patch.object(legacy, "_get_collection", return_value=collection),
        patch("rag_solution.data_ingestion.ingestion.get_embeddings_for_vector_store") as embed,
        pytest.raises(ValueError, match=r"profile mismatch.*reindex"),
    ):
        ingestion._embed_documents_batch([document])
    embed.assert_not_called()
    assert document.chunks[0].embeddings is None


def test_local_default_batches_reassemble_relative_indexes_in_global_order() -> None:
    texts = [f"chunk-{i}" for i in range(12)]
    expected = [[(i + 1) / 100] * DIMS for i in range(12)]
    with patch("vectordbs.utils.embeddings.OpenAI") as client:
        create = client.return_value.__enter__.return_value.embeddings.create
        create.side_effect = [
            _response(expected[0:5][::-1], indices=list(reversed(range(5)))),
            _response(expected[5:10][::-1], indices=list(reversed(range(5)))),
            _response(expected[10:12][::-1], indices=[1, 0]),
        ]
        assert get_embeddings_for_vector_store(texts, _settings()) == expected
    assert [call.kwargs["input"] for call in create.call_args_list] == [texts[:5], texts[5:10], texts[10:]]
    client.assert_called_once()


def test_local_cloud_e2e_batch_size_sixteen_packs_under_byte_budget() -> None:
    """cloud-e2e uses EMBEDDING_BATCH_SIZE=16; packing must stay under the 64KiB budget."""
    texts = [f"annual-report-chunk-{i:04d}" for i in range(40)]
    expected = [[(i + 1) / 100] * DIMS for i in range(40)]
    with patch("vectordbs.utils.embeddings.OpenAI") as client:
        create = client.return_value.__enter__.return_value.embeddings.create
        create.side_effect = [
            _response(expected[0:16]),
            _response(expected[16:32]),
            _response(expected[32:40]),
        ]
        assert get_embeddings_for_vector_store(texts, _settings(EMBEDDING_BATCH_SIZE=16)) == expected
    assert [call.kwargs["input"] for call in create.call_args_list] == [
        texts[:16],
        texts[16:32],
        texts[32:40],
    ]


def test_local_byte_limit_splits_before_configured_count_without_truncation() -> None:
    # Unicode causes conservative JSON escaping to consume multiple bytes per character.
    texts = ["é" * 16, "ç" * 16, "漢" * 16]
    with patch("vectordbs.utils.embeddings.OpenAI") as client:
        create = client.return_value.__enter__.return_value.embeddings.create
        create.side_effect = [_response([[0.1] * DIMS]), _response([[0.2] * DIMS]), _response([[0.3] * DIMS])]
        result = get_embeddings_for_vector_store(
            texts, _settings(EMBEDDING_BATCH_SIZE=8, EMBEDDING_LOCAL_MAX_REQUEST_BYTES=230)
        )
    assert result == [[0.1] * DIMS, [0.2] * DIMS, [0.3] * DIMS]
    assert [call.kwargs["input"] for call in create.call_args_list] == [[text] for text in texts]


def test_local_oversized_later_item_fails_preflight_without_any_http() -> None:
    with patch("vectordbs.utils.embeddings.OpenAI") as client:
        with pytest.raises(ValueError, match=r"single embedding input.*byte limit"):
            get_embeddings_for_vector_store(
                ["first short", "x" * 500], _settings(EMBEDDING_LOCAL_MAX_REQUEST_BYTES=230)
            )
        client.assert_not_called()


@pytest.mark.parametrize(
    "overrides", [{"EMBEDDING_BATCH_SIZE": 0}, {"EMBEDDING_BATCH_SIZE": -1}, {"EMBEDDING_LOCAL_MAX_REQUEST_BYTES": 0}]
)
def test_local_invalid_batch_budget_fails_without_http(overrides: dict[str, int]) -> None:
    with patch("vectordbs.utils.embeddings.OpenAI") as client:
        with pytest.raises(ValueError, match="positive"):
            get_embeddings_for_vector_store("chunk", _settings(**overrides))
        client.assert_not_called()


def _two_multichunk_documents() -> list[Document]:
    return [
        Document(
            document_id=f"doc-{d}",
            chunks=[
                DocumentChunk(document_id=f"doc-{d}", chunk_id=f"chunk-{d}-{i}", text=f"text-{d}-{i}") for i in range(n)
            ],
        )
        for d, n in enumerate([3, 4])
    ]


def test_actual_document_store_uses_local_batching_and_preserves_chunk_assignment() -> None:
    settings = _settings(EMBEDDING_BATCH_SIZE=3)
    store = _store(settings)
    documents = _two_multichunk_documents()
    collection = _marked_collection(store)
    expected = [[(i + 1) / 100] * DIMS for i in range(7)]
    with (
        patch("vectordbs.utils.embeddings.OpenAI") as client,
        patch.object(store, "_get_collection", return_value=collection),
    ):
        create = client.return_value.__enter__.return_value.embeddings.create
        create.side_effect = [
            _response(expected[:3][::-1], indices=[2, 1, 0]),
            _response(expected[3:6][::-1], indices=[2, 1, 0]),
            _response(expected[6:]),
        ]
        DocumentStore(store, "profile", settings)._embed_documents_batch(documents)
    assert [chunk.embeddings for doc in documents for chunk in doc.chunks] == expected
    assert len(create.call_args_list) == 3


@pytest.mark.parametrize(
    "later_response, reason",
    [
        (_response([[0.2] * DIMS]), "count mismatch"),
        (_response([[0.2] * DIMS, [0.3] * DIMS], model="wrong"), "response model"),
        (_response([[0.2] * DIMS, [0.3] * DIMS], indices=[0, 0]), "duplicate input indexes"),
        (_response([[0.2] * (DIMS - 1), [0.3] * DIMS]), "dimension mismatch"),
    ],
)
def test_actual_document_store_later_batch_failure_assigns_no_vectors(
    later_response: SimpleNamespace, reason: str
) -> None:
    settings = _settings(EMBEDDING_BATCH_SIZE=5)
    store = _store(settings)
    docs = _two_multichunk_documents()
    collection = _marked_collection(store)
    with (
        patch("vectordbs.utils.embeddings.OpenAI") as client,
        patch.object(store, "_get_collection", return_value=collection),
    ):
        create = client.return_value.__enter__.return_value.embeddings.create
        create.side_effect = [_response([[0.1] * DIMS] * 5), later_response]
        with pytest.raises(ValueError, match=reason):
            DocumentStore(store, "profile", settings)._embed_documents_batch(docs)
    assert len(create.call_args_list) == 2
    assert all(chunk.embeddings is None for doc in docs for chunk in doc.chunks)
    collection.insert.assert_not_called()


def test_batch_budgets_do_not_change_embedding_profile_identity() -> None:
    previous = get_local_embedding_profile(_settings())
    bounded = get_local_embedding_profile(_settings(EMBEDDING_BATCH_SIZE=8, EMBEDDING_LOCAL_MAX_REQUEST_BYTES=16384))
    assert previous is not None and bounded is not None
    assert previous.fingerprint == bounded.fingerprint


def test_real_sdk_serialized_request_respects_local_byte_cap() -> None:
    # Use the actual SDK HTTP serializer, with only the remote endpoint stubbed.
    texts = ["é" * 16, "ç" * 16, "漢" * 16]
    bodies: list[bytes] = []
    observed: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content)
        payload = json.loads(request.content)
        observed.extend(payload["input"])
        return httpx.Response(
            200,
            json={
                "object": "list",
                "model": MODEL,
                "data": [
                    {"object": "embedding", "index": i, "embedding": [0.25] * DIMS}
                    for i, _ in enumerate(payload["input"])
                ],
                "usage": {"prompt_tokens": 0, "total_tokens": 0},
            },
        )

    def create_client(**kwargs: object) -> OpenAI:
        return OpenAI(
            api_key="test-only",
            base_url=ENDPOINT,
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
            max_retries=0,
        )

    with patch("vectordbs.utils.embeddings.OpenAI", side_effect=create_client):
        result = get_embeddings_for_vector_store(
            texts, _settings(EMBEDDING_BATCH_SIZE=8, EMBEDDING_LOCAL_MAX_REQUEST_BYTES=230)
        )
    assert len(result) == len(texts)
    assert observed == texts
    assert [len(json.loads(body)["input"]) for body in bodies] == [1, 1, 1]
    assert all(len(body) <= 230 for body in bodies)
