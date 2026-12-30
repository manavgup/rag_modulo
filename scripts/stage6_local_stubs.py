#!/usr/bin/env python3
"""Minimal OpenAI-compatible embedding + chat stubs for local Stage 6 evidence."""

from __future__ import annotations

import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
from sentence_transformers import SentenceTransformer

EMBED_PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
CHAT_PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8081
MODEL = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")


def _json_response(handler: BaseHTTPRequestHandler, code: int, payload: dict) -> None:
    body = json.dumps(payload).encode()
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class EmbeddingHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        return

    def do_GET(self):
        if self.path in ("/health", "/v1/health"):
            _json_response(self, 200, {"status": "ok"})
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path not in ("/v1/embeddings", "/embeddings"):
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length)
        data = json.loads(raw)
        inputs = data["input"]
        if isinstance(inputs, str):
            inputs = [inputs]
        vectors = MODEL.encode(inputs, normalize_embeddings=True)
        _json_response(
            self,
            200,
            {
                "object": "list",
                "data": [
                    {"object": "embedding", "index": i, "embedding": vec.tolist()}
                    for i, vec in enumerate(vectors)
                ],
                "model": data.get("model", "all-MiniLM-L6-v2"),
            },
        )


class ChatHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        return

    def do_POST(self):
        if self.path not in ("/v1/chat/completions", "/chat/completions"):
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", 0))
        data = json.loads(self.rfile.read(length))
        messages = data.get("messages") or []
        blob = "\n".join(str(m.get("content", "")) for m in messages)
        last = str(messages[-1].get("content", "")) if messages else ""
        question_gen = (
            re.search(r"num_questions|generate\s+\d+\s+questions|question_generation", blob, re.I)
            or (len(last) > 400 and not last.strip().endswith("?"))
            or "STAGE6_PAGE_" in last
        )
        if question_gen:
            content = "\n".join(
                [
                    "What does the operational overview on page 3 describe?",
                    "How is revenue recognition summarized on page 45?",
                    "What regulatory risks appear in appendix B?",
                ]
            )
        elif "STAGE6_ALPHA_MARKER" in blob or "STAGE6_BRAVO_MARKER" in blob or "STAGE6_CHARLIE_MARKER" in blob:
            content = (
                "The collection covers the operational overview (page 3), revenue recognition (page 45), "
                "and appendix regulatory risks, grounded in retrieved chunks."
            )
        else:
            m = re.search(r"page 2[^.\n]*", blob, re.I)
            content = m.group(0) if m else "Grounded answer from retrieved document context."
        _json_response(
            self,
            200,
            {
                "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
                "model": data.get("model", "stub"),
            },
        )


def serve(handler, port: int) -> None:
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    print(f"stub listening on {port}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    threading.Thread(target=serve, args=(EmbeddingHandler, EMBED_PORT), daemon=True).start()
    serve(ChatHandler, CHAT_PORT)