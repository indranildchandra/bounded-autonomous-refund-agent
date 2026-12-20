"""The Ollama client against a local stub server: request shape, auth, retries, errors."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import pytest

from refund_agent import llm


class Stub(BaseHTTPRequestHandler):
    responses: ClassVar[list] = []
    seen: ClassVar[list] = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Stub.seen.append({"path": self.path, "body": body, "auth": self.headers.get("Authorization")})
        code, payload = Stub.responses.pop(0)
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

    def log_message(self, *a):
        pass


@pytest.fixture
def stub(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Stub.responses, Stub.seen = [], []
    monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("OLLAMA_API_KEY", "secret")
    yield Stub
    server.shutdown()


OK = (200, {"model": "test-model", "message": {"role": "assistant", "content": "{}"},
            "prompt_eval_count": 10, "eval_count": 3})


def test_request_shape_and_usage(stub):
    stub.responses = [OK]
    reply = llm.chat([{"role": "user", "content": "hi"}], schema={"type": "object"})
    sent = stub.seen[0]
    assert sent["path"] == "/api/chat"
    assert sent["body"]["format"] == {"type": "object"} and sent["body"]["stream"] is False
    assert sent["body"]["options"]["temperature"] == 0
    assert (reply.tokens_in, reply.tokens_out) == (10, 3)


def test_key_is_never_sent_to_plain_http(stub):
    stub.responses = [OK]
    llm.chat([{"role": "user", "content": "hi"}])
    assert stub.seen[0]["auth"] is None


def test_retries_then_succeeds(stub, monkeypatch):
    monkeypatch.setenv("LLM_MAX_RETRIES", "2")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    stub.responses = [(503, {"error": "busy"}), OK]
    assert llm.chat([{"role": "user", "content": "hi"}]).attempts == 2


def test_non_retryable_error_is_clear(stub):
    stub.responses = [(402, {"error": "Add usage credits"})]
    with pytest.raises(llm.LLMError, match="402"):
        llm.chat([{"role": "user", "content": "hi"}])
