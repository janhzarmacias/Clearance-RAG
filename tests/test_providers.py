"""Adaptadores de LLM con el SDK real contra un servidor local de mentira (sin claves ni red)."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import anthropic
import openai
import pytest

from conftest import make_chunk
from rag_acl.providers import ProviderError
from rag_acl.providers.anthropic_provider import AnthropicProvider
from rag_acl.providers.openai_provider import OpenAIProvider

GOOD = json.dumps({"sufficient": True, "answer": "USD 30", "citations": ["GEN-001#1"]})


@pytest.fixture
def stub():
    state = {"status": 200, "body": {}, "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers["Content-Length"])
            state["requests"].append((self.path, dict(self.headers), json.loads(self.rfile.read(length))))
            payload = json.dumps(state["body"]).encode()
            self.send_response(state["status"])
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()


def claude_reply(text=GOOD, stop_reason="end_turn"):
    return {
        "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
        "content": [{"type": "text", "text": text}] if text else [],
        "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


def openai_reply(content=GOOD, finish_reason="stop"):
    return {
        "id": "c", "object": "chat.completion", "created": 0, "model": "m",
        "choices": [{"index": 0, "finish_reason": finish_reason,
                     "message": {"role": "assistant", "content": content}}],
    }


def claude(stub):
    client = anthropic.Anthropic(api_key="test", base_url=stub["url"], max_retries=0)
    return AnthropicProvider("claude-opus-5-5", client)


def compatible(stub):
    return OpenAIProvider("deployment", openai.OpenAI(api_key="test", base_url=stub["url"], max_retries=0))


def test_claude_requests_structured_output(stub):
    stub["body"] = claude_reply()
    draft = claude(stub).generate("¿Tope?", [make_chunk()])
    assert draft.sufficient and draft.cited_chunk_ids == ("GEN-001#1",)
    assert (draft.usage.model, draft.usage.input_tokens, draft.usage.output_tokens) == ("claude-opus-5-5", 1, 1)
    path, headers, body = stub["requests"][0]
    assert path.startswith("/v1/messages")
    assert body["model"] == "claude-opus-5-5"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in headers["anthropic-beta"]
    assert "GEN-001#1" in body["messages"][0]["content"]


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_claude_refusal_or_truncation_abstains(stub, stop_reason):
    stub["body"] = claude_reply(stop_reason=stop_reason)
    assert not claude(stub).generate("q", [make_chunk()]).sufficient


def test_openai_compatible_requests_strict_schema(stub):
    stub["body"] = openai_reply()
    assert compatible(stub).generate("¿Tope?", [make_chunk()]).sufficient
    _, _, body = stub["requests"][0]
    assert body["model"] == "deployment" and body["response_format"]["json_schema"]["strict"] is True


def test_openai_content_filter_abstains(stub):
    stub["body"] = openai_reply(finish_reason="content_filter")
    assert not compatible(stub).generate("q", [make_chunk()]).sufficient


@pytest.mark.parametrize("build", [claude, compatible])
def test_provider_outage_is_reported_not_swallowed(stub, build):
    stub["status"], stub["body"] = 500, {"error": {"type": "api_error", "message": "boom"}}
    with pytest.raises(ProviderError):
        build(stub).generate("q", [make_chunk()])
