from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator

from app.backend.providers.base import (
    ChatRequest,
    LLMProvider,
    ModelInfo,
    ProviderHealth,
    StreamEvent,
)


class MockProvider(LLMProvider):
    """Deterministic offline provider for zero-GPU demo, air-gapped testing, and E2E verification."""

    MODELS = [
        ModelInfo(
            name="hamta-offline-pro",
            family="hamta",
            parameter_size="7B",
            quantization="Q4_K_M",
            supports_vision=True,
            supports_tools=True,
            supports_reasoning=True,
            loaded=True,
            vram_bytes=0,
        ),
        ModelInfo(
            name="hamta-offline-coder",
            family="hamta",
            parameter_size="7B",
            quantization="Q4_K_M",
            supports_vision=False,
            supports_tools=True,
            supports_reasoning=True,
            loaded=True,
            vram_bytes=0,
        ),
        ModelInfo(
            name="hamta-offline-fast",
            family="hamta",
            parameter_size="3B",
            quantization="Q4_K_M",
            supports_vision=False,
            supports_tools=True,
            supports_reasoning=False,
            loaded=True,
            vram_bytes=0,
        ),
    ]

    async def health_check(self) -> ProviderHealth:
        return ProviderHealth(
            ok=True,
            provider_name=self.name,
            provider_type="mock",
            latency_ms=1,
            message="Offline Demo Provider Ready",
            models_count=len(self.MODELS),
            loaded_models=[{"name": m.name, "vram_bytes": 0} for m in self.MODELS],
        )

    async def list_models(self) -> list[ModelInfo]:
        return list(self.MODELS)

    async def stream_chat(self, request: ChatRequest) -> AsyncIterator[StreamEvent]:
        user_msgs = [m for m in request.messages if m.role == "user"]
        last_msg = user_msgs[-1] if user_msgs else request.messages[-1]
        prompt = last_msg.content.strip()
        is_persian = bool(re.search(r"[\u0600-\u06FF]", prompt))

        # Support structured JSON schema output (e.g. Admin Copilot or JSON mode)
        if request.json_schema:
            payload = json.dumps({"ok": True, "model": request.model, "echo": prompt[:80]}, ensure_ascii=False)
            yield StreamEvent(type="content", text=payload, provider_name=self.name, model_name=request.model)
            yield StreamEvent(
                type="done",
                tokens_in=max(8, len(prompt.split()) * 2),
                tokens_out=max(10, len(payload.split()) * 2),
                provider_name=self.name,
                model_name=request.model,
            )
            return

        if is_persian:
            thinking = (
                f"در حال تحلیل درخواست با مدل «{request.model}» در حالت آفلاین...\n"
                "۱) بررسی زمینه گفتگو و اسناد بازیابی‌شده.\n"
                "۲) تنظیم ساختار پاسخ دقیق و مستند به زبان فارسی."
            )
        else:
            thinking = (
                f"Analyzing request with offline model '{request.model}'...\n"
                "1) Checking conversation context and retrieved RAG evidence.\n"
                "2) Structuring a concise, grounded response."
            )

        for chunk in [thinking[i : i + 32] for i in range(0, len(thinking), 32)]:
            if request.cancel_event and request.cancel_event.is_set():
                return
            yield StreamEvent(type="thinking", text=chunk, provider_name=self.name, model_name=request.model)
            await asyncio.sleep(0.005)

        # Look for injected RAG context in system messages
        rag_note = ""
        for m in request.messages:
            if m.role == "system" and "[DOC:" in m.content:
                lines = [ln.strip() for ln in m.content.splitlines() if ln.strip().startswith("[DOC:")]
                if lines:
                    rag_note = "\n\n" + (
                        f"بر اساس اسناد بازیابی‌شده: {lines[0]}"
                        if is_persian
                        else f"Based on retrieved evidence: {lines[0]}"
                    )
                break

        vision_note = ""
        if last_msg.images:
            vision_note = (
                f"\n\n🖼 **{len(last_msg.images)} تصویر پیوست دریافت و تحلیل شد.**"
                if is_persian
                else f"\n\n🖼 **Received and inspected {len(last_msg.images)} attached image(s).**"
            )

        if "```" in prompt or any(k in prompt.lower() for k in ("code", "python", "کد", "تابع", "function")):
            if is_persian:
                answer = (
                    f"پاسخ فنی توسط **{request.model}**:\n\n"
                    f"درخواست شما (`{prompt[:60]}`) بررسی شد. نمونه پیاده‌سازی تمیز:\n\n"
                    "```python\ndef solve(data: list[int]) -> int:\n    return sum(x for x in data if x > 0)\n```"
                    f"{rag_note}{vision_note}"
                )
            else:
                answer = (
                    f"Response from **{request.model}**:\n\n"
                    f"Here is a clean implementation for `{prompt[:60]}`:\n\n"
                    "```python\ndef solve(data: list[int]) -> int:\n    return sum(x for x in data if x > 0)\n```"
                    f"{rag_note}{vision_note}"
                )
        else:
            if is_persian:
                answer = (
                    f"پاسخ **{request.model}** (حالت کاملاً آفلاین):\n\n"
                    f"پرسش شما: «{prompt[:120]}»\n\n"
                    "- تمام پردازش به‌صورت محلی و بدون ارسال داده به اینترنت انجام شده است.\n"
                    "- برای اتصال به مدل‌های بزرگ محلی، از پنل ادمین سرویس Ollama یا vLLM را فعال کنید."
                    f"{rag_note}{vision_note}"
                )
            else:
                answer = (
                    f"Response from **{request.model}** (100% Offline Mode):\n\n"
                    f"You asked: \"{prompt[:120]}\"\n\n"
                    "- Processed entirely offline with zero external network calls.\n"
                    "- Connect Ollama or vLLM in the Admin Panel for local GPU inference."
                    f"{rag_note}{vision_note}"
                )

        for chunk in [answer[i : i + 28] for i in range(0, len(answer), 28)]:
            if request.cancel_event and request.cancel_event.is_set():
                return
            yield StreamEvent(type="content", text=chunk, provider_name=self.name, model_name=request.model)
            await asyncio.sleep(0.005)

        tokens_in = max(12, sum(len(m.content.split()) for m in request.messages) * 2)
        tokens_out = max(20, len(answer.split()) * 2)
        yield StreamEvent(
            type="done",
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            provider_name=self.name,
            model_name=request.model,
        )
