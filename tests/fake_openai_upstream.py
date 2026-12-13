"""A tiny OpenAI-compatible upstream for CI: proves that a provider added
with `thoth provider add` really reaches it through CLIProxyAPI."""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

API_KEY = "sk-fake-upstream"
MODELS = ["fake-model-a", "fake-model-b"]


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorised(self):
        return self.headers.get("authorization") == f"Bearer {API_KEY}"

    def do_GET(self):
        if not self._authorised():
            return self._send(401, {"error": "bad key"})
        if self.path.rstrip("/").endswith("/models"):
            return self._send(200, {"object": "list", "data": [{"id": m, "object": "model"} for m in MODELS]})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._authorised():
            return self._send(401, {"error": "bad key"})
        length = int(self.headers.get("content-length", 0))
        request = json.loads(self.rfile.read(length) or b"{}")
        if request.get("model") not in MODELS:
            return self._send(404, {"error": f"unknown model {request.get('model')}"})
        self._send(200, {
            "id": "chatcmpl-fake", "object": "chat.completion", "model": request["model"],
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "pong"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        })


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 9999), Handler).serve_forever()
