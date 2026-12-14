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


class OllamaProvider(LLMProvider):
    """Ollama native REST API provider (/api/chat, /api/tags, /api/ps, /api/embed)."""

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
                resp = await client.get("/api/tags")
                resp.raise_for_status()
                data = resp.json()
                models = data.get("models", [])
                loaded: list[dict[str, Any]] = []
                try:
                    ps_resp = await client.get("/api/ps")
                    if ps_resp.status_code == 200:
                        loaded = ps_resp.json().get("models", [])
                except Exception:
                    pass
                latency_ms = int((time.perf_counter() - t0) * 1000)
                return ProviderHealth(
                    ok=True,
                    provider_name=self.name,
                    provider_type="ollama",
                    latency_ms=latency_ms,
                    message="Connected",
                    models_count=len(models),
                    loaded_models=loaded,
                )
        except Exception as exc:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return ProviderHealth(
                ok=False,
                provider_name=self.name,
                provider_type="ollama",
                latency_ms=latency_ms,
                message=str(exc),
            )

    async def list_models(self) -> list[ModelInfo]:
        async with self._client() as client:
            resp = await client.get("/api/tags")
            resp.raise_for_status()
            models_raw = resp.json().get("models", [])
            loaded_map: dict[str, int] = {}
            try:
                ps_resp = await client.get("/api/ps")
                if ps_resp.status_code == 200:
                    for item in ps_resp.json().get("models", []):
                        loaded_map[item.get("name", "")] = int(item.get("size_vram", 0))
            except Exception:
                pass

            out: list[ModelInfo] = []
            for m in models_raw:
                name = m.get("name", "")
                details = m.get("details") or {}
                lower_name = name.lower()
                out.append(
                    ModelInfo(
                        name=name,
                        size_bytes=m.get("size"),
                        family=details.get("family"),
                        parameter_size=details.get("parameter_size"),
                        quantization=details.get("quantization_level"),
                        supports_vision=any(
                            k in lower_name for k in ("vision", "vl", "llava", "minicpm", "gemma3", "llama3.2-vision")
                        ),
                        supports_tools=True,
                        supports_reasoning=any(k in lower_name for k in ("r1", "qwq", "think", "reason")),
                        loaded=name in loaded_map,
                        vram_bytes=loaded_map.get(name),
                    )
                )
            return out

    async def load_model(self, model: str, keep_alive: str = "10m") -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.post("/api/generate", json={"model": model, "keep_alive": keep_alive})
            resp.raise_for_status()
            return {"ok": True, "message": f"Loaded {model} (keep_alive={keep_alive})"}

    async def unload_model(self, model: str) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.post("/api/generate", json={"model": model, "keep_alive": 0})
            resp.raise_for_status()
            return {"ok": True, "message": f"Unloaded {model}"}

    async def embed(self, model: str, texts: list[str]) -> list[list[float]] | None:
        try:
            async with self._client() as client:
                resp = await client.post("/api/embed", json={"model": model, "input": texts})
                resp.raise_for_status()
                embs = resp.json().get("embeddings")
                if isinstance(embs, list) and len(embs) == len(texts):
                    return embs
        except Exception:
            return None
        return None

    async def stream_chat(self, request: ChatRequest) -> AsyncIterator[StreamEvent]:
        messages_payload: list[dict[str, Any]] = []
        for msg in request.messages:
            entry: dict[str, Any] = {"role": msg.role, "content": msg.content}
            if msg.images:
                entry["images"] = msg.images
            if msg.tool_calls:
                entry["tool_calls"] = msg.tool_calls
            messages_payload.append(entry)

        p = request.params
        options: dict[str, Any] = {
            "temperature": p.temperature,
            "top_p": p.top_p,
            "top_k": p.top_k,
            "min_p": p.min_p,
            "repeat_penalty": p.repeat_penalty,
            "presence_penalty": p.presence_penalty,
            "frequency_penalty": p.frequency_penalty,
            "num_ctx": p.num_ctx,
            "num_predict": p.max_tokens,
        }
        if p.seed is not None:
            options["seed"] = p.seed
        if p.stop:
            options["stop"] = p.stop
        if p.mirostat:
            options["mirostat"] = p.mirostat

        body: dict[str, Any] = {
            "model": request.model,
            "messages": messages_payload,
            "stream": True,
            "options": options,
            "keep_alive": p.keep_alive,
        }
        if request.tools:
            body["tools"] = request.tools
        if request.json_schema:
            body["format"] = request.json_schema

        think_parser = ThinkTagParser()
        tokens_in = 0
        tokens_out = 0

        async with self._client() as client:
            async with client.stream("POST", "/api/chat", json=body) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if request.cancel_event and request.cancel_event.is_set():
                        return
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    msg_obj = data.get("message") or {}

                    if msg_obj.get("thinking"):
                        yield StreamEvent(
                            type="thinking",
                            text=msg_obj["thinking"],
                            provider_name=self.name,
                            model_name=request.model,
                        )

                    content = msg_obj.get("content") or ""
                    if content:
                        for kind, chunk_text in think_parser.feed(content):
                            yield StreamEvent(
                                type=kind,
                                text=chunk_text,
                                provider_name=self.name,
                                model_name=request.model,
                            )

                    for tc in msg_obj.get("tool_calls") or []:
                        yield StreamEvent(
                            type="tool_call",
                            tool_call=tc,
                            provider_name=self.name,
                            model_name=request.model,
                        )

                    if data.get("done"):
                        for kind, tail in think_parser.flush():
                            yield StreamEvent(
                                type=kind,
                                text=tail,
                                provider_name=self.name,
                                model_name=request.model,
                            )
                        tokens_in = int(data.get("prompt_eval_count") or 0)
                        tokens_out = int(data.get("eval_count") or 0)
                        yield StreamEvent(
                            type="done",
                            tokens_in=tokens_in,
                            tokens_out=tokens_out,
                            provider_name=self.name,
                            model_name=request.model,
                        )
                        return
