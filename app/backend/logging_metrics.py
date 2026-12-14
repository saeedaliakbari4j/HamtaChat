from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from typing import Any

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from starlette.responses import Response

from app.backend.config import get_settings

CHAT_REQUESTS_TOTAL = Counter(
    "hamtachat_chat_requests_total",
    "Total chat generation requests",
    ["provider", "model", "status"],
)
TOKENS_GENERATED_TOTAL = Counter(
    "hamtachat_tokens_generated_total",
    "Total output tokens generated",
    ["provider", "model"],
)
REQUEST_LATENCY_SECONDS = Histogram(
    "hamtachat_request_latency_seconds",
    "Chat completion latency in seconds",
    ["provider", "model"],
)
ACTIVE_STREAMS_GAUGE = Gauge(
    "hamtachat_active_streams",
    "Number of active streaming LLM generations",
)
QUEUED_REQUESTS_GAUGE = Gauge(
    "hamtachat_queued_requests",
    "Number of queued LLM requests waiting for concurrency slot",
)


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging() -> logging.Logger:
    settings = get_settings()
    logger = logging.getLogger("hamtachat")
    if logger.handlers:
        return logger
    logger.setLevel(logging.DEBUG if settings.DEBUG else logging.INFO)
    fmt = JsonLogFormatter()

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(fmt)
    logger.addHandler(stream_handler)

    try:
        log_file = settings.logs_dir / "hamtachat.log"
        file_handler = RotatingFileHandler(log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
        file_handler.setFormatter(fmt)
        logger.addHandler(file_handler)
    except OSError:
        pass
    return logger


def metrics_response() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
