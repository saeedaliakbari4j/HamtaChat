from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ChatMessageInput:
    role: str
    content: str
    images: list[str] = field(default_factory=list)  # base64 strings
    tool_calls: list[dict[str, Any]] | None = None
    tool_call_id: str | None = None
    name: str | None = None


@dataclass
class GenerationParams:
    temperature: float = 0.7
    top_p: float = 0.9
    top_k: int = 40
    min_p: float = 0.05
    repeat_penalty: float = 1.1
    presence_penalty: float = 0.0
    frequency_penalty: float = 0.0
    seed: int | None = None
    stop: list[str] = field(default_factory=list)
    mirostat: int = 0
    num_ctx: int = 8192
    max_tokens: int = 2048
    keep_alive: str = "10m"


@dataclass
class ChatRequest:
    model: str
    messages: list[ChatMessageInput]
    params: GenerationParams = field(default_factory=GenerationParams)
    tools: list[dict[str, Any]] | None = None
    json_schema: dict[str, Any] | None = None
    stream: bool = True
    cancel_event: asyncio.Event | None = None


@dataclass
class StreamEvent:
    type: str  # thinking | content | tool_call | fallback | done | error
    text: str = ""
    tool_call: dict[str, Any] | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    provider_name: str = ""
    model_name: str = ""
    error: str | None = None


@dataclass
class ModelInfo:
    name: str
    size_bytes: int | None = None
    family: str | None = None
    parameter_size: str | None = None
    quantization: str | None = None
    supports_vision: bool = False
    supports_tools: bool = True
    supports_reasoning: bool = False
    loaded: bool = False
    vram_bytes: int | None = None


@dataclass
class ProviderHealth:
    ok: bool
    provider_name: str
    provider_type: str
    latency_ms: int
    message: str = "OK"
    models_count: int = 0
    loaded_models: list[dict[str, Any]] = field(default_factory=list)


class ThinkTagParser:
    """Incrementally separates <think>...</think> blocks from normal content."""

    def __init__(self) -> None:
        self._in_think = False
        self._buf = ""

    def feed(self, chunk: str) -> list[tuple[str, str]]:
        """Return list of (kind, text) where kind is 'thinking' or 'content'."""
        self._buf += chunk
        out: list[tuple[str, str]] = []
        while self._buf:
            if not self._in_think:
                idx = self._buf.find("<think>")
                if idx == -1:
                    # keep possible partial tag at tail
                    safe_len = max(0, len(self._buf) - 6)
                    if self._buf.endswith(("<", "<t", "<th", "<thi", "<thin", "<think")):
                        if safe_len > 0:
                            out.append(("content", self._buf[:safe_len]))
                            self._buf = self._buf[safe_len:]
                        break
                    out.append(("content", self._buf))
                    self._buf = ""
                else:
                    if idx > 0:
                        out.append(("content", self._buf[:idx]))
                    self._buf = self._buf[idx + 7 :]
                    self._in_think = True
            else:
                idx = self._buf.find("</think>")
                if idx == -1:
                    safe_len = max(0, len(self._buf) - 7)
                    if self._buf.endswith(("<", "</", "</t", "</th", "</thi", "</thin", "</think")):
                        if safe_len > 0:
                            out.append(("thinking", self._buf[:safe_len]))
                            self._buf = self._buf[safe_len:]
                        break
                    out.append(("thinking", self._buf))
                    self._buf = ""
                else:
                    if idx > 0:
                        out.append(("thinking", self._buf[:idx]))
                    self._buf = self._buf[idx + 8 :]
                    self._in_think = False
        return [(k, v) for k, v in out if v]

    def flush(self) -> list[tuple[str, str]]:
        if not self._buf:
            return []
        kind = "thinking" if self._in_think else "content"
        text = self._buf
        self._buf = ""
        return [(kind, text)]


class LLMProvider(ABC):
    """Unified interface for local inference engines (Ollama, vLLM, Mock)."""

    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: str | None = None,
        timeout_sec: int = 120,
        extra_headers: dict[str, str] | None = None,
        transport: Any = None,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_sec = timeout_sec
        self.extra_headers = extra_headers or {}
        self.transport = transport

    @abstractmethod
    async def health_check(self) -> ProviderHealth:
        ...

    @abstractmethod
    async def list_models(self) -> list[ModelInfo]:
        ...

    @abstractmethod
    async def stream_chat(self, request: ChatRequest) -> AsyncIterator[StreamEvent]:
        ...

    async def load_model(self, model: str, keep_alive: str = "10m") -> dict[str, Any]:
        return {"ok": True, "message": f"Model {model} ready"}

    async def unload_model(self, model: str) -> dict[str, Any]:
        return {"ok": True, "message": f"Model {model} unloaded"}

    async def embed(self, model: str, texts: list[str]) -> list[list[float]] | None:
        return None
