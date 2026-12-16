"""OllamaClient tests against a local stdlib HTTP server — no real Ollama, no network."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from docsqa.llm import OllamaClient, OllamaError

# These tests run an in-process stdlib HTTP stub on 127.0.0.1; the autouse network
# guard in conftest.py exempts this marker (loopback stub, NOT Ollama).
pytestmark = pytest.mark.localhttp


class Handler(BaseHTTPRequestHandler):
    state = {"embed_calls": 0, "fail_times": 0}

    def log_message(self, *args):  # silence
        pass

    def _send(self, code: int, obj: dict):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/version":
            self._send(200, {"version": "0.40.14-test"})
        elif self.path == "/api/tags":
            self._send(
                200,
                {
                    "models": [
                        {
                            "name": "fake-embed:latest",
                            "digest": "abc123",
                            "details": {"context_length": 2048, "embedding_length": 8},
                            "capabilities": ["embedding"],
                        }
                    ]
                },
            )
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/api/show":
            self._send(200, {"model": payload.get("model"), "digest": "abc123"})
        elif self.path == "/api/embed":
            Handler.state["embed_calls"] += 1
            if Handler.state["fail_times"] > 0:
                Handler.state["fail_times"] -= 1
                self._send(500, {"error": "boom"})
                return
            if payload.get("truncate") is not False:
                self._send(400, {"error": "this client must send truncate=false"})
                return
            inputs = payload["input"]
            self._send(
                200,
                {
                    "model": payload["model"],
                    "embeddings": [[float(i)] * 8 for i in range(len(inputs))],
                    "prompt_eval_count": sum(len(t.split()) for t in inputs),
                },
            )
        else:
            self._send(404, {"error": "not found"})


@pytest.fixture()
def server():
    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    t.join()


def test_version_and_model_info(server):
    c = OllamaClient(server, timeout=5, max_retries=1)
    assert c.version() == "0.40.14-test"
    info = c.model_info("fake-embed")
    assert info.digest == "abc123"
    assert info.context_length == 2048
    assert info.embedding_length == 8


def test_model_missing_hint(server):
    c = OllamaClient(server, timeout=5, max_retries=1)
    with pytest.raises(OllamaError, match="ollama pull"):
        c.model_info("nope")


def test_embed_batch_and_retry(server):
    Handler.state["fail_times"] = 2  # two transient 500s, then success
    c = OllamaClient(server, timeout=5, max_retries=3, backoff=0.01)
    res = c.embed("fake-embed", ["a b", "c d e"], truncate=False)
    assert len(res.embeddings) == 2
    assert res.prompt_eval_count == 5  # total over the batch
    assert Handler.state["embed_calls"] == 3


def test_embed_400_is_loud_not_retried(server):
    c = OllamaClient(server, timeout=5, max_retries=3, backoff=0.01)
    before = Handler.state["embed_calls"]
    with pytest.raises(OllamaError, match="HTTP 400"):
        c.embed("fake-embed", ["x"], truncate=True)  # server rejects truncate!=False
    assert Handler.state["embed_calls"] == before + 1  # no retries on 4xx


def test_connection_refused_clean_message():
    c = OllamaClient("http://127.0.0.1:1", timeout=2, max_retries=1, backoff=0.01)
    with pytest.raises(OllamaError, match="ollama serve"):
        c.version()


def test_embed_one(server):
    c = OllamaClient(server, timeout=5, max_retries=1)
    vec, n = c.embed_one("fake-embed", "hello world")
    assert len(vec) == 8
    assert n == 2
