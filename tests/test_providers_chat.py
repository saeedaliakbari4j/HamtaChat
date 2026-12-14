from __future__ import annotations

import json

import httpx
import pytest

from app.backend.providers.base import ChatMessageInput, ChatRequest
from app.backend.providers.ollama import OllamaProvider
from app.backend.providers.vllm import VLLMProvider
from tests.conftest import login_user, register_and_login


@pytest.mark.asyncio
async def test_ollama_provider_streaming_tags_and_think_parsing():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "qwen2.5:7b", "size": 4_000_000_000, "details": {"parameter_size": "7B"}}
                    ]
                },
            )
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:7b", "size_vram": 3_500_000_000}]})
        if request.url.path == "/api/chat":
            lines = [
                json.dumps({"message": {"role": "assistant", "content": "<think>plan"}, "done": False}),
                json.dumps({"message": {"role": "assistant", "content": "ning</think>Hello!"}, "done": False}),
                json.dumps({"message": {"role": "assistant", "content": ""}, "done": True, "prompt_eval_count": 10, "eval_count": 5}),
            ]
            return httpx.Response(200, content=("\n".join(lines) + "\n").encode("utf-8"))
        return httpx.Response(404)

    prov = OllamaProvider("test-ollama", "http://ollama.local", transport=httpx.MockTransport(handler))
    health = await prov.health_check()
    assert health.ok and health.models_count == 1
    models = await prov.list_models()
    assert models[0].loaded is True and models[0].vram_bytes == 3_500_000_000

    req = ChatRequest(model="qwen2.5:7b", messages=[ChatMessageInput(role="user", content="Hi")])
    events = [ev async for ev in prov.stream_chat(req)]
    thinking = "".join(e.text for e in events if e.type == "thinking")
    content = "".join(e.text for e in events if e.type == "content")
    assert thinking == "planning"
    assert content == "Hello!"
    assert any(e.type == "done" and e.tokens_out == 5 for e in events)


@pytest.mark.asyncio
async def test_vllm_provider_streaming_and_models():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "deepseek-r1-distill", "owned_by": "vllm"}]})
        if request.url.path == "/v1/chat/completions":
            sse = (
                'data: {"choices":[{"delta":{"reasoning_content":"step 1"}}]}\n\n'
                'data: {"choices":[{"delta":{"content":"Final Answer"}}]}\n\n'
                'data: {"choices":[],"usage":{"prompt_tokens":14,"completion_tokens":7}}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, content=sse.encode("utf-8"))
        return httpx.Response(404)

    prov = VLLMProvider("test-vllm", "http://vllm.local", transport=httpx.MockTransport(handler))
    models = await prov.list_models()
    assert models[0].name == "deepseek-r1-distill"
    assert models[0].supports_reasoning is True

    req = ChatRequest(model="deepseek-r1-distill", messages=[ChatMessageInput(role="user", content="Test")])
    events = [ev async for ev in prov.stream_chat(req)]
    assert "".join(e.text for e in events if e.type == "thinking") == "step 1"
    assert "".join(e.text for e in events if e.type == "content") == "Final Answer"
    assert any(e.type == "done" and e.tokens_in == 14 and e.tokens_out == 7 for e in events)


@pytest.mark.asyncio
async def test_chat_stream_and_automatic_fallback(test_app):
    """Local Ollama is enabled at priority 10 (unreachable port); manager auto-falls back to Mock (priority 99)."""
    client, _ = test_app
    u_headers = await register_and_login(client, "streamer")

    resp = await client.post(
        "/api/chat/stream",
        json={"prompt": "سلام، یک تابع پایتون بنویس", "use_rag": False},
        headers=u_headers,
    )
    assert resp.status_code == 200
    body = resp.text
    assert "event: meta" in body
    assert "event: content" in body
    assert "event: done" in body


@pytest.mark.asyncio
async def test_admin_live_llm_settings_and_rollback(test_app):
    client, _ = test_app
    a_headers = await login_user(client, "admin", "Admin@123456")
    await client.post(
        "/api/auth/change-password",
        json={"current_password": "Admin@123456", "new_password": "AdminChanged@123"},
        headers=a_headers,
    )

    upd = await client.put(
        "/api/admin/llm-settings",
        json={"config": {"temperature": 0.25, "num_ctx": 16384}, "summary": "Low temp test"},
        headers=a_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["version_num"] == 2
    assert upd.json()["config"]["temperature"] == 0.25

    rb = await client.post("/api/admin/llm-settings/rollback/1", headers=a_headers)
    assert rb.status_code == 200
    assert rb.json()["active_version"] == 1
    assert rb.json()["config"]["temperature"] == 0.7
