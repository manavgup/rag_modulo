"""Offline verification of the disposable cloud proof model input contract."""

import ast
import contextlib
import hashlib
import io
import json
import math
import re
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2] / "frontend/e2e/smoke"


class FakeTensor:
    def __init__(self, rows: list[list[float]]) -> None:
        self.rows = rows

    def __getitem__(self, _key: object) -> Self:
        return self

    def to(self, *_args: object) -> Self:
        return self

    def tolist(self) -> list[list[float]]:
        return self.rows


class FakeAttention:
    shape = (2, 512)

    def __getitem__(self, _key: object) -> Self:
        return self

    def sum(self) -> int:
        return 2


class FakeTokenizer:
    def __init__(self) -> None:
        self.encoded_calls: list[dict[str, Any]] = []
        self.pad_calls: list[tuple[dict[str, Any], dict[str, Any]]] = []
        self.drop = False

    def __call__(self, texts: list[str], **kwargs: Any) -> dict[str, Any]:
        self.encoded_calls.append(kwargs)
        ids = [[1] * int(text) for text in texts]
        if self.drop:
            ids = ids[:-1]
        return {"input_ids": ids, "attention_mask": [[1] * len(row) for row in ids]}

    def pad(self, encoded: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        self.pad_calls.append((encoded, kwargs))
        return {"input_ids": encoded["input_ids"], "attention_mask": FakeAttention()}


class FakeModel:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.override: list[list[float]] | None = None

    def __call__(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        rows = self.override if self.override is not None else [[1.0] + [0.0] * 1023 for _ in kwargs["input_ids"]]
        return SimpleNamespace(last_hidden_state=FakeTensor(rows))


class FakeRequest:
    def __init__(self, inputs: object) -> None:
        body = json.dumps({"model": "Qwen/Qwen3-Embedding-0.6B", "input": inputs, "dimensions": 1024}).encode()
        self.path = "/v1/embeddings"
        self.headers = {"Content-Length": str(len(body))}
        self.rfile = io.BytesIO(body)
        self.responses: list[tuple[int, dict[str, Any] | None]] = []

    def json_response(self, code: int, result: dict[str, Any]) -> None:
        self.responses.append((code, result))

    def send_error(self, code: int) -> None:
        self.responses.append((code, None))


def _normalize(pooled: FakeTensor, **_kwargs: Any) -> FakeTensor:
    return pooled


def _endpoint_without_model_load() -> tuple[dict[str, Any], FakeTokenizer, FakeModel]:
    # Run actual endpoint functions/class from the repository; bypass only the
    # top-level model load and HTTP listener. No real weights, requests or sockets.
    source = ROOT / "serve-qwen.py"
    tree = ast.parse(source.read_text())
    nodes = [
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.ClassDef))
        and node.name in {"InputLimitError", "prepare_batch", "embed", "Handler"}
    ]
    nodes += [
        node
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id in {"MODEL_ID", "REVISION", "DIMENSIONS", "MAX_TOKENS"}
    ]
    tokenizer = FakeTokenizer()
    model = FakeModel()
    torch = SimpleNamespace(inference_mode=lambda: lambda f: f, float32="fixture")
    env = {
        "tokenizer": tokenizer,
        "model": model,
        "torch": torch,
        "normalize": _normalize,
        "BaseHTTPRequestHandler": BaseHTTPRequestHandler,
        "time": time,
        "json": json,
        "hashlib": hashlib,
        "math": math,
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"), env)
    return env, tokenizer, model


def _call(
    inputs: object, alter: Callable[[FakeTokenizer, FakeModel], None] | None = None
) -> tuple[tuple[int, dict[str, Any] | None], FakeTokenizer, FakeModel]:
    env, tokenizer, model = _endpoint_without_model_load()
    if alter:
        alter(tokenizer, model)
    request = FakeRequest(inputs)
    with contextlib.redirect_stdout(io.StringIO()):
        env["Handler"].do_POST(request)
    assert len(request.responses) == 1
    return request.responses[0], tokenizer, model


def test_endpoint_tokenizer_never_requests_truncation() -> None:
    tree = ast.parse((ROOT / "serve-qwen.py").read_text())
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tokenizer"
    ]
    assert len(calls) == 1
    keywords = {item.arg: item.value for item in calls[0].keywords}
    assert ast.literal_eval(keywords["truncation"]) is False
    assert "max_length" not in keywords


def test_exact_limit_and_short_input_preserve_complete_order() -> None:
    (status, data), tokenizer, model = _call(["512", "7"])
    assert status == 200 and data is not None
    assert [row["index"] for row in data["data"]] == [0, 1]
    assert [len(row["embedding"]) for row in data["data"]] == [1024, 1024]
    assert tokenizer.encoded_calls == [{"padding": False, "truncation": False, "return_attention_mask": True}]
    assert len(tokenizer.pad_calls) == 1
    assert [len(row) for row in tokenizer.pad_calls[0][0]["input_ids"]] == [512, 7]
    assert len(model.calls) == 1


def test_oversized_second_item_rejects_whole_batch_before_pad_and_model() -> None:
    (status, data), tokenizer, model = _call(["2", "513"])
    assert status == 400 and data is not None
    assert "data" not in data and "no vectors" in data["error"]["message"]
    assert not tokenizer.pad_calls and not model.calls
    assert tokenizer.encoded_calls[0]["truncation"] is False


def test_wrong_tokenizer_batch_count_rejects_without_partial_vectors() -> None:
    (status, data), tokenizer, model = _call(["2", "3"], lambda t, _m: setattr(t, "drop", True))
    assert status == 400 and data is not None and "data" not in data
    assert not tokenizer.pad_calls and not model.calls


def test_invalid_non_list_input_rejected_before_tokenizer() -> None:
    (status, data), tokenizer, model = _call({"2": "3"})
    assert status == 500 and data is None
    assert not tokenizer.encoded_calls and not model.calls


FULL = [1.0] + [0.0] * 1023


@pytest.mark.parametrize(
    "bad",
    [[FULL], [FULL, [0.0] * 1024], [FULL, [1.0] * 768], [FULL, [float("nan")] + [0.0] * 1023]],
    ids=["partial", "zero", "wrong_dimensions", "nan"],
)
def test_invalid_model_output_rejects_entire_response(bad: list[list[float]]) -> None:
    (status, data), _tokenizer, model = _call(["2", "3"], lambda _t, m: setattr(m, "override", bad))
    assert status != 200 and data is None
    assert len(model.calls) == 1


def test_prefetch_only_runtime_assets_and_retains_exact_model_weight_pins() -> None:
    source = ROOT / "prefetch-enabled-docling.py"
    tree = ast.parse(source.read_text())
    # Parse literal declarations rather than execute the downloading script.
    hf = [
        node.value
        for node in tree.body
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name)
        and node.value.func.id == "hf"
    ]
    assert len(hf) == 5
    weights = {}
    for call in hf:
        repo, revision, _folder, rows = [ast.literal_eval(arg) for arg in call.args]
        assert re.fullmatch("[0-9a-f]{40}", revision)
        for name, size, digest in rows:
            assert ".pdf" not in name.lower()
            assert type(size) is int and size > 0 and re.fullmatch("[0-9a-f]{64}", digest)
            if name.endswith((".safetensors", ".gguf")):
                weights[(repo, revision, name)] = (size, digest)
    assert weights[("Qwen/Qwen3-Embedding-0.6B", "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3", "model.safetensors")] == (
        1191586416,
        "0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd",
    )
    assert weights[("Qwen/Qwen3-1.7B-GGUF", "90862c4b9d2787eaed51d12237eafdfe7c5f6077", "Qwen3-1.7B-Q8_0.gguf")] == (
        1834426016,
        "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a",
    )
    extra = [
        row
        for node in tree.body
        if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and node.target.id == "tasks"
        for row in node.value.elts
    ]
    assert len(extra) == 3
    urls = {ast.literal_eval(row.elts[0]) for row in extra}
    assert urls == {
        "https://github.com/ggml-org/llama.cpp/releases/download/b13735/llama-b13735-bin-ubuntu-x64.tar.gz",
        "https://github.com/JaidedAI/EasyOCR/releases/download/pre-v1.1.6/craft_mlt_25k.zip",
        "https://github.com/JaidedAI/EasyOCR/releases/download/v1.3/latin_g2.zip",
    }
    assert ".pdf" not in source.read_text().lower()
    dockerfile = (ROOT / "Dockerfile.generation-proof").read_text()
    assert "FROM ${BASE_IMAGE}" in dockerfile and dockerfile.rstrip().endswith("USER backend")
