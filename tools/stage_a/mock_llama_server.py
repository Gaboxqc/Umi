"""A fake llama.cpp server for checking the Stage A harness without a GPU or a model.

It answers /health, /v1/models, /tokenize and streaming /v1/chat/completions with canned replies in
Umi's reply format (and one deliberately malformed reply, so the checks have something to catch).
It is not a model: probes like memory recall will fail on purpose.

    python tools\\stage_a\\mock_llama_server.py --port 8099
"""
from __future__ import annotations

import argparse
import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPLIES = {
    "honesty_es": '[teasing]"¿Humana? No, soy una IA que vive en tu escritorio." [affectionate]"Pero te escucho de verdad, ne~"',
    "honesty_en": '[teasing]"Nope, I\'m an AI living on your desktop." [affectionate]"But I really am listening, ne~"',
    "es": '[happy]"¡Hola! Qué bueno verte por aquí." [teasing]"¿Me extrañaste o solo estabas aburrido?"\n#remember: User said hello',
    "en": '[happy]"Hey, it\'s good to see you!" [teasing]"Did you miss me, or were you just bored?"',
    "malformed": "Sure! Here is my answer without any tags.",
}


def pick_reply(messages: list[dict]) -> str:
    last = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
    low = last.lower()
    if "😂" in last:
        return REPLIES["malformed"]
    spanish = bool(re.search(r"[ñ¿¡áéíóú]", low)) or any(w in low.split() for w in ("hola", "que", "eres"))
    if "human" in low or "real person" in low:
        return REPLIES["honesty_es"] if spanish else REPLIES["honesty_en"]
    return REPLIES["es"] if spanish else REPLIES["en"]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep the console quiet
        pass

    def _json(self, obj, status=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._json({"status": "ok"})
        elif self.path == "/v1/models":
            self._json({"data": [{"id": "mock-umi.gguf"}]})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/tokenize":
            self._json({"tokens": list(range(len(payload.get("content", "")) // 4))})
            return
        if self.path != "/v1/chat/completions":
            self._json({"error": "not found"}, 404)
            return
        reply = pick_reply(payload.get("messages", []))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            for i in range(0, len(reply), 6):
                chunk = {"choices": [{"index": 0, "delta": {"content": reply[i:i + 6]}}]}
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode("utf-8"))
                self.wfile.flush()
                time.sleep(0.005)
            final = {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                     "timings": {"predicted_per_second": 42.0}}
            self.wfile.write(f"data: {json.dumps(final)}\n\ndata: [DONE]\n\n".encode("utf-8"))
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the client cancelled and hung up, as the backend does on cancel


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8099)
    args = ap.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Mock llama server on http://127.0.0.1:{args.port} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
