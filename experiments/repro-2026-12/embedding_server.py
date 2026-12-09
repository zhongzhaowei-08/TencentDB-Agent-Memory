#!/usr/bin/env python3
"""Minimal OpenAI-compatible embedding server backed by fastembed (ONNX, CPU).

Why this exists: MemoryCore's semantic recall is off by default and, when on,
expects an OpenAI-compatible `POST /v1/embeddings`. The experiment needs a
fully local embedding model so that "semantic recall on/off" can be compared
without any hosted embedding service.

Usage:
    HF_ENDPOINT=https://hf-mirror.com python embedding_server.py
    # env: EMBED_MODEL (default jinaai/jina-embeddings-v2-base-zh)
    #      EMBED_PORT  (default 18080)

Endpoints:
    GET  /health            -> {"status":"ok","model":...,"dim":...,"mode":...}
    GET  /v1/models         -> OpenAI-style model list
    POST /v1/embeddings     -> OpenAI-style embeddings (ignores `dimensions`)
    POST /admin/mode        -> {"mode":"ok"|"error"|"timeout"} fault injection
                               (used by the degradation experiment)

The model is downloaded on first start through huggingface_hub, which honours
HF_ENDPOINT (set it to a mirror if huggingface.co is unreachable).
"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastembed import TextEmbedding

MODEL = os.environ.get("EMBED_MODEL", "jinaai/jina-embeddings-v2-base-zh")
PORT = int(os.environ.get("EMBED_PORT", "18080"))
# mode: "ok" | "error" (HTTP 500) | "timeout" (sleep past the client timeout)
STATE = {"mode": os.environ.get("EMBED_MODE", "ok"), "calls": 0, "errors": 0}

t0 = time.time()
model = TextEmbedding(model_name=MODEL)
_dim = None


def _dim_of():
    global _dim
    if _dim is None:
        _dim = len(next(iter(model.embed(["dim probe"]))).tolist())
    return _dim


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, code, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0].rstrip("/")
        if path in ("/health", "/v1/health"):
            return self._send(200, {"status": "ok", "model": MODEL, "dim": _dim_of(), "mode": STATE["mode"], "calls": STATE["calls"]})
        if path == "/v1/models":
            return self._send(200, {"object": "list", "data": [{"id": MODEL, "object": "model", "owned_by": "local"}]})
        return self._send(404, {"error": {"message": f"not found: {self.path}", "type": "invalid_request_error"}})

    def do_POST(self):
        path = self.path.split("?")[0].rstrip("/")
        n = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except Exception as exc:  # noqa: BLE001
            return self._send(400, {"error": {"message": f"invalid json: {exc}", "type": "invalid_request_error"}})

        if path == "/admin/mode":
            mode = body.get("mode", "ok")
            if mode not in ("ok", "error", "timeout"):
                return self._send(400, {"error": {"message": "mode must be ok|error|timeout"}})
            STATE["mode"] = mode
            sys.stderr.write(f"[embed] mode -> {mode}\n")
            return self._send(200, {"mode": mode})

        if not path.endswith("/embeddings"):
            return self._send(404, {"error": {"message": f"not found: {self.path}", "type": "invalid_request_error"}})

        if STATE["mode"] == "error":
            STATE["errors"] += 1
            return self._send(500, {"error": {"message": "injected embedding failure", "type": "server_error"}})
        if STATE["mode"] == "timeout":
            STATE["errors"] += 1
            time.sleep(float(body.get("_sleep", 30)))
            return self._send(504, {"error": {"message": "injected embedding timeout", "type": "server_error"}})

        inp = body.get("input")
        if isinstance(inp, str):
            inp = [inp]
        if not inp or not isinstance(inp, list):
            return self._send(400, {"error": {"message": "input must be a string or a non-empty list", "type": "invalid_request_error"}})

        t = time.time()
        STATE["calls"] += 1
        vecs = [v.tolist() for v in model.embed(inp)]
        tokens = sum(len(x) for x in inp)
        sys.stderr.write(f"[embed] {len(inp)} text(s) dim={len(vecs[0])} in {(time.time() - t) * 1000:.0f}ms\n")
        return self._send(200, {
            "object": "list",
            "data": [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vecs)],
            "model": body.get("model", MODEL),
            "usage": {"prompt_tokens": tokens, "total_tokens": tokens},
        })

    def log_message(self, fmt, *args):  # keep the access log on stderr
        sys.stderr.write("[embed] " + (fmt % args) + "\n")


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    sys.stderr.write(f"[embed] model={MODEL} dim={_dim_of()} listening on http://127.0.0.1:{PORT} (load {time.time() - t0:.1f}s)\n")
    sys.stderr.flush()
    srv.serve_forever()


if __name__ == "__main__":
    main()
