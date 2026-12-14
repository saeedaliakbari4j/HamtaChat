from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.backend.providers.base import (
    ChatRequest,
    LLMProvider,
    ModelInfo,
    ProviderHealth,
    StreamEvent,
    ThinkTagParser,
)


class VLLMProvider(LLMProvider):
    """OpenAI-compatible vLLM provider (/v1/chat/completions, /v1/models, /v1/embeddings)."""

    def _client(self) -> httpx.AsyncClient:
        headers = dict(self.extra_headers)
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        kwargs: dict[str, Any] = {
            "base_url": self.base_url,
            "headers": headers,
            "timeout": httpx.Timeout(self.timeout_sec, connect=10.0),
        }
        if self.transport is not None:
            kwargs["transport"] = self.transport
        return httpx.AsyncClient(**kwargs)

    async def health_check(self) -> ProviderHealth:
        t0 = time.perf_counter()
        try:
            async with self._client() as client:
                resp = await client.get("/v1/models")
                resp.raise_for_status()
                models = resp.json().get("data", [])
                latency_ms = int((time.perf_counter() - t0) * 1000)
                return ProviderHealth(
                    ok=True,
                    provider_name=self.name,
                    provider_type="vllm",
                    latency_ms=latency_ms,
                    message="Connected",
                    models_count=len(models),
                    loaded_models=[{"name": m.get("id", ""), "vram_bytes": None} for m in models],
                )
        except Exception as exc:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return ProviderHealth(
                ok=False,
                provider_name=self.name,
                provider_type="vllm",
                latency_ms=latency_ms,
                message=str(exc),
            )

    async def list_models(self) -> list[ModelInfo]:
        async with self._client() as client:
            resp = await client.get("/v1/models")
            resp.raise_for_status()
            items = resp.json().get("data", [])
            out: list[ModelInfo] = []
            for item in items:
                mid = item.get("id", "")
                lower = mid.lower()
                out.append(
                    ModelInfo(
                        name=mid,
                        family=item.get("owned_by", "vllm"),
                        supports_vision=any(k in lower for k in ("vl", "vision", "llava", "pixtral")),
                        supports_tools=True,
                        supports_reasoning=any(k in lower for k in ("r1", "qwq", "reason", "think")),
                        loaded=True,
                    )
                )
            return out

    async def embed(self, model: str, texts: list[str]) -> list[list[float]] | None:
        try:
            async with self._client() as client:
                resp = await client.post("/v1/embeddings", json={"model": model, "input": texts})
                resp.raise_for_status()
                data = resp.json().get("data", [])
                data.sort(key=lambda x: x.get("index", 0))
                embs = [d["embedding"] for d in data]
                if len(embs) == len(texts):
                    return embs
        except Exception:
            return None
        return None

    async def stream_chat(self, request: ChatRequest) -> AsyncIterator[StreamEvent]:
        messages_payload: list[dict[str, Any]] = []
        for msg in request.messages:
            if msg.images:
                content_parts: list[dict[str, Any]] = [{"type": "text", "text": msg.content}]
                for img_b64 in msg.images:
                    url = img_b64 if img_b64.startswith("data:") else f"data:image/png;base64,{img_b64}"
                    content_parts.append({"type": "image_url", "image_url": {"url": url}})
                messages_payload.append({"role": msg.role, "content": content_parts})
            else:
                entry: dict[str, Any] = {"role": msg.role, "content": msg.content}
                if msg.tool_calls:
                    entry["tool_calls"] = msg.tool_calls
                if msg.tool_call_id:
                    entry["tool_call_id"] = msg.tool_call_id
                messages_payload.append(entry)

        p = request.params
        body: dict[str, Any] = {
            "model": request.model,
            "messages": messages_payload,
            "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": p.temperature,
            "top_p": p.top_p,
            "max_tokens": p.max_tokens,
            "presence_penalty": p.presence_penalty,
            "frequency_penalty": p.frequency_penalty,
            "extra_body": {
                "top_k": p.top_k,
                "min_p": p.min_p,
                "repetition_penalty": p.repeat_penalty,
            },
        }
        if p.seed is not None:
            body["seed"] = p.seed
        if p.stop:
            body["stop"] = p.stop
        if request.tools:
            body["tools"] = request.tools
        if request.json_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "structured_output", "schema": request.json_schema},
            }

        think_parser = ThinkTagParser()
        tokens_in = 0
        tokens_out = 0
        tool_call_buffers: dict[int, dict[str, Any]] = {}

        async with self._client() as client:
            async with client.stream("POST", "/v1/chat/completions", json=body) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if request.cancel_event and request.cancel_event.is_set():
                        return
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    data = json.loads(raw)
                    usage = data.get("usage")
                    if usage:
                        tokens_in = int(usage.get("prompt_tokens") or tokens_in)
                        tokens_out = int(usage.get("completion_tokens") or tokens_out)

                    for choice in data.get("choices") or []:
                        delta = choice.get("delta") or {}
                        reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                        if reasoning:
                            yield StreamEvent(
                                type="thinking",
                                text=reasoning,
                                provider_name=self.name,
                                model_name=request.model,
                            )
                        content = delta.get("content") or ""
                        if content:
                            for kind, chunk_text in think_parser.feed(content):
                                yield StreamEvent(
                                    type=kind,
                                    text=chunk_text,
                                    provider_name=self.name,
                                    model_name=request.model,
                                )
                        for tc in delta.get("tool_calls") or []:
                            idx = int(tc.get("index", 0))
                            buf = tool_call_buffers.setdefault(
                                idx,
                                {"id": tc.get("id", f"call_{idx}"), "type": "function", "function": {"name": "", "arguments": ""}},
                            )
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                buf["function"]["name"] += fn["name"]
                            if fn.get("arguments"):
                                buf["function"]["arguments"] += fn["arguments"]

        for kind, tail in think_parser.flush():
            yield StreamEvent(type=kind, text=tail, provider_name=self.name, model_name=request.model)
        for tc in tool_call_buffers.values():
            yield StreamEvent(type="tool_call", tool_call=tc, provider_name=self.name, model_name=request.model)
        yield StreamEvent(
            type="done",
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            provider_name=self.name,
            model_name=request.model,
        )
