from __future__ import annotations

import asyncio
import shutil
import subprocess
import time
from collections import deque
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.logging_metrics import (
    ACTIVE_STREAMS_GAUGE,
    CHAT_REQUESTS_TOTAL,
    QUEUED_REQUESTS_GAUGE,
    REQUEST_LATENCY_SECONDS,
    TOKENS_GENERATED_TOTAL,
)
from app.backend.models import LLMProviderConfig, LLMSettingsVersion, UsageMetric
from app.backend.providers.base import ChatRequest, LLMProvider, ProviderHealth, StreamEvent
from app.backend.providers.mock import MockProvider
from app.backend.providers.ollama import OllamaProvider
from app.backend.providers.vllm import VLLMProvider
from app.backend.security import decrypt_secret
from app.backend.seed import DEFAULT_LLM_SETTINGS


def build_provider_instance(cfg: LLMProviderConfig) -> LLMProvider:
    api_key = decrypt_secret(cfg.api_key_encrypted)
    headers = {str(k): str(v) for k, v in (cfg.extra_headers_json or {}).items()}
    ptype = cfg.provider_type.lower()
    if ptype == "ollama":
        return OllamaProvider(cfg.name, cfg.base_url, api_key=api_key, timeout_sec=cfg.timeout_sec, extra_headers=headers)
    if ptype == "vllm":
        return VLLMProvider(cfg.name, cfg.base_url, api_key=api_key, timeout_sec=cfg.timeout_sec, extra_headers=headers)
    return MockProvider(cfg.name, cfg.base_url, api_key=api_key, timeout_sec=cfg.timeout_sec, extra_headers=headers)


class ProviderManager:
    """Manages active LLM providers, concurrency, queue counters, cancellation, and fallback."""

    def __init__(self) -> None:
        self._max_concurrency = 8
        self._semaphore = asyncio.Semaphore(8)
        self._active_streams: dict[str, asyncio.Event] = {}
        self._queued_count = 0
        self._recent_tps: deque[float] = deque(maxlen=25)

    def configure_concurrency(self, max_concurrency: int) -> None:
        max_c = max(1, min(64, int(max_concurrency)))
        if max_c != self._max_concurrency:
            self._max_concurrency = max_c
            self._semaphore = asyncio.Semaphore(max_c)

    def register_stream(self, stream_id: str) -> asyncio.Event:
        ev = asyncio.Event()
        self._active_streams[stream_id] = ev
        return ev

    def cancel_stream(self, stream_id: str) -> bool:
        ev = self._active_streams.get(stream_id)
        if ev is not None:
            ev.set()
            return True
        return False

    def unregister_stream(self, stream_id: str) -> None:
        self._active_streams.pop(stream_id, None)

    @property
    def active_count(self) -> int:
        return len(self._active_streams)

    @property
    def queued_count(self) -> int:
        return self._queued_count

    @property
    def avg_tokens_per_sec(self) -> float:
        if not self._recent_tps:
            return 0.0
        return round(sum(self._recent_tps) / len(self._recent_tps), 2)

    async def get_live_llm_settings(self, db: AsyncSession) -> dict[str, Any]:
        res = await db.execute(
            select(LLMSettingsVersion).where(LLMSettingsVersion.is_active.is_(True)).order_by(LLMSettingsVersion.id.desc())
        )
        ver = res.scalar_one_or_none()
        cfg = dict(DEFAULT_LLM_SETTINGS)
        if ver and isinstance(ver.config_json, dict):
            cfg.update(ver.config_json)
        self.configure_concurrency(int(cfg.get("max_concurrency", 8)))
        return cfg

    async def get_ordered_providers(
        self, db: AsyncSession, preferred_provider_name: str | None = None
    ) -> list[tuple[LLMProviderConfig, LLMProvider]]:
        res = await db.execute(
            select(LLMProviderConfig)
            .where(LLMProviderConfig.is_enabled.is_(True))
            .order_by(LLMProviderConfig.is_default.desc(), LLMProviderConfig.priority.asc(), LLMProviderConfig.id.asc())
        )
        configs = list(res.scalars().all())
        if preferred_provider_name:
            configs.sort(key=lambda c: 0 if c.name == preferred_provider_name else 1)
        return [(c, build_provider_instance(c)) for c in configs]

    async def list_all_models(self, db: AsyncSession) -> list[dict[str, Any]]:
        ordered = await self.get_ordered_providers(db)
        results: list[dict[str, Any]] = []
        for cfg, prov in ordered:
            try:
                models = await asyncio.wait_for(prov.list_models(), timeout=5.0)
                for m in models:
                    results.append(
                        {
                            "provider_id": cfg.id,
                            "provider_name": cfg.name,
                            "provider_type": cfg.provider_type,
                            "model": m.name,
                            "supports_vision": m.supports_vision,
                            "supports_tools": m.supports_tools,
                            "supports_reasoning": m.supports_reasoning,
                            "loaded": m.loaded,
                            "vram_bytes": m.vram_bytes,
                            "parameter_size": m.parameter_size,
                        }
                    )
            except Exception:
                if cfg.default_model:
                    results.append(
                        {
                            "provider_id": cfg.id,
                            "provider_name": cfg.name,
                            "provider_type": cfg.provider_type,
                            "model": cfg.default_model,
                            "supports_vision": False,
                            "supports_tools": True,
                            "supports_reasoning": False,
                            "loaded": False,
                            "vram_bytes": None,
                            "parameter_size": None,
                        }
                    )
        return results

    async def stream_with_fallback(
        self,
        db: AsyncSession,
        request: ChatRequest,
        preferred_provider: str | None = None,
        allow_fallback: bool = True,
        user_id: int | None = None,
    ) -> AsyncIterator[StreamEvent]:
        ordered = await self.get_ordered_providers(db, preferred_provider_name=preferred_provider)
        if not ordered:
            yield StreamEvent(type="error", error="No enabled LLM providers configured.")
            return

        self._queued_count += 1
        QUEUED_REQUESTS_GAUGE.set(self._queued_count)
        acquired = False
        try:
            await self._semaphore.acquire()
            acquired = True
            self._queued_count = max(0, self._queued_count - 1)
            QUEUED_REQUESTS_GAUGE.set(self._queued_count)
            ACTIVE_STREAMS_GAUGE.inc()

            last_error = "Unknown error"
            attempts = ordered if allow_fallback else ordered[:1]
            for idx, (cfg, prov) in enumerate(attempts):
                if request.cancel_event and request.cancel_event.is_set():
                    return
                target_model = request.model
                if idx > 0:
                    target_model = cfg.default_model or request.model
                    yield StreamEvent(
                        type="fallback",
                        text=f"Fallback to {cfg.name} ({target_model})",
                        provider_name=cfg.name,
                        model_name=target_model,
                    )
                req_copy = ChatRequest(
                    model=target_model,
                    messages=request.messages,
                    params=request.params,
                    tools=request.tools,
                    json_schema=request.json_schema,
                    stream=request.stream,
                    cancel_event=request.cancel_event,
                )
                t0 = time.perf_counter()
                emitted_any = False
                tokens_in = 0
                tokens_out = 0
                try:
                    async for ev in prov.stream_chat(req_copy):
                        if ev.type in ("thinking", "content", "tool_call"):
                            emitted_any = True
                        if ev.type == "done":
                            tokens_in = ev.tokens_in
                            tokens_out = ev.tokens_out
                        yield ev
                    elapsed = max(0.001, time.perf_counter() - t0)
                    tps = round(tokens_out / elapsed, 2) if tokens_out else 0.0
                    if tps > 0:
                        self._recent_tps.append(tps)
                    CHAT_REQUESTS_TOTAL.labels(cfg.name, target_model, "ok").inc()
                    TOKENS_GENERATED_TOTAL.labels(cfg.name, target_model).inc(tokens_out)
                    REQUEST_LATENCY_SECONDS.labels(cfg.name, target_model).observe(elapsed)
                    db.add(
                        UsageMetric(
                            user_id=user_id,
                            provider_name=cfg.name,
                            model_name=target_model,
                            tokens_in=tokens_in,
                            tokens_out=tokens_out,
                            latency_ms=int(elapsed * 1000),
                            tokens_per_sec=tps,
                            status="ok",
                            estimated_cost=round((tokens_in + tokens_out) * 0.000001, 6),
                        )
                    )
                    await db.commit()
                    return
                except Exception as exc:
                    last_error = f"{cfg.name}: {exc}"
                    CHAT_REQUESTS_TOTAL.labels(cfg.name, target_model, "error").inc()
                    if emitted_any:
                        yield StreamEvent(type="error", error=last_error)
                        return
                    continue

            yield StreamEvent(type="error", error=f"All providers failed: {last_error}")
        finally:
            if not acquired:
                self._queued_count = max(0, self._queued_count - 1)
                QUEUED_REQUESTS_GAUGE.set(self._queued_count)
            else:
                ACTIVE_STREAMS_GAUGE.dec()
                self._semaphore.release()

    async def probe_gpu(self) -> list[dict[str, Any]]:
        if not shutil.which("nvidia-smi"):
            return []
        try:
            proc = await asyncio.to_thread(
                subprocess.run,
                [
                    "nvidia-smi",
                    "--query-gpu=name,memory.used,memory.total,utilization.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if proc.returncode != 0:
                return []
            gpus: list[dict[str, Any]] = []
            for line in proc.stdout.strip().splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 4:
                    gpus.append(
                        {
                            "name": parts[0],
                            "vram_used_mb": int(float(parts[1])),
                            "vram_total_mb": int(float(parts[2])),
                            "utilization_pct": int(float(parts[3])),
                        }
                    )
            return gpus
        except Exception:
            return []

    async def get_live_status(self, db: AsyncSession) -> dict[str, Any]:
        ordered = await self.get_ordered_providers(db)
        health_list: list[ProviderHealth] = []
        for _cfg, prov in ordered:
            health_list.append(await prov.health_check())
        gpus = await self.probe_gpu()
        return {
            "active_requests": self.active_count,
            "queued_requests": self.queued_count,
            "max_concurrency": self._max_concurrency,
            "avg_tokens_per_sec": self.avg_tokens_per_sec,
            "gpus": gpus,
            "providers": [
                {
                    "ok": h.ok,
                    "provider_name": h.provider_name,
                    "provider_type": h.provider_type,
                    "latency_ms": h.latency_ms,
                    "message": h.message,
                    "models_count": h.models_count,
                    "loaded_models": h.loaded_models,
                }
                for h in health_list
            ],
        }


provider_manager = ProviderManager()
