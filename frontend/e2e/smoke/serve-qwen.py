"""Disposable private proof endpoint for real pinned Qwen0.6 CPU embeddings only."""

import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import math
from pathlib import Path
import time

import torch
from torch.nn.functional import normalize
from transformers import AutoModel, AutoTokenizer

MODEL_ID = "Qwen/Qwen3-Embedding-0.6B"
REVISION = "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
MODEL = Path("/opt/atlas-qwen")
DIMENSIONS = 1024
torch.set_num_threads(2)
started = time.monotonic()
tokenizer = AutoTokenizer.from_pretrained(MODEL, padding_side="left", local_files_only=True, trust_remote_code=False)
model = AutoModel.from_pretrained(MODEL, dtype=torch.bfloat16, local_files_only=True, trust_remote_code=False).eval()
print("REAL_MODEL", MODEL_ID, "revision", REVISION, "dtype", next(model.parameters()).dtype,
      "device", next(model.parameters()).device, "parameters", sum(p.numel() for p in model.parameters()),
      "load_seconds", round(time.monotonic() - started, 3), flush=True)


@torch.inference_mode()
def embed(texts):
    batch = tokenizer(texts, padding=True, truncation=True, max_length=512, return_tensors="pt")
    hidden = model(**batch).last_hidden_state
    attention = batch["attention_mask"]
    # Official Qwen last-token pooling; use normalized float32 vectors for Milvus.
    if attention[:, -1].sum() == attention.shape[0]:
        pooled = hidden[:, -1]
    else:
        lengths = attention.sum(dim=1) - 1
        pooled = hidden[torch.arange(hidden.shape[0]), lengths]
    return normalize(pooled.to(torch.float32), p=2, dim=1).tolist()


class Handler(BaseHTTPRequestHandler):
    def json_response(self, code, result):
        body = json.dumps(result).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self.json_response(200, {"ready": True, "model": MODEL_ID, "revision": REVISION, "dimensions": DIMENSIONS})
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/v1/embeddings":
            self.send_error(404)
            return
        now = time.monotonic()
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= 65536:
                raise ValueError("Request body outside proof limit")
            payload = json.loads(self.rfile.read(length))
            if payload["model"] != MODEL_ID:
                raise ValueError("Wrong model")
            inputs = payload["input"]
            if isinstance(inputs, str):
                inputs = [inputs]
            if not 0 < len(inputs) <= 16 or not all(isinstance(text, str) and text for text in inputs):
                raise ValueError("Invalid embedding inputs")
            if payload.get("dimensions", DIMENSIONS) != DIMENSIONS:
                raise ValueError("Wrong requested dimensionality")
            vectors = embed(inputs)
            if not all(len(v) == DIMENSIONS and all(math.isfinite(x) for x in v) for v in vectors):
                raise ValueError("Invalid real embedding output")
            result = {"object": "list", "model": MODEL_ID,
                      "data": [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vectors)],
                      "usage": {"prompt_tokens": 0, "total_tokens": 0}}
            self.json_response(200, result)
            print("REAL_HTTP_EMBEDDING", json.dumps({
                "input_count": len(inputs),
                "input_sha256": [hashlib.sha256(text.encode()).hexdigest() for text in inputs],
                "model": MODEL_ID, "revision": REVISION, "vector_dimensions": [len(v) for v in vectors],
                "seconds": round(time.monotonic() - now, 3),
            }), flush=True)
        except Exception as error:
            print("REAL EMBEDDING FAILED", type(error).__name__, str(error), flush=True)
            self.send_error(500)

    def log_message(self, *args):
        pass


# Private Compose network only; no published host port.
HTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
