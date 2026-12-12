"""Structured logging.

One line per event, JSON by default so a host's log viewer can filter on fields
(``run_id``, ``node``, ``event``, ``outcome``) instead of grepping prose. Set
``LOG_FORMAT=text`` for readable local runs.

Every field is flat and cheap: no nested objects, no secrets, no posting text.
The rule for callers: log the shape of what happened (counts, ids, latencies,
token counts, outcome), never the payload.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from contextlib import contextmanager
from typing import Any, Iterator

LOGGER_NAME = "scout"
_CONFIGURED = False

#: Fields promoted to top level of the JSON line, in this order.
_EXTRA_FIELDS = (
    "event", "run_id", "node", "stage", "provider", "model", "outcome", "reason",
    "latency_ms", "tokens_in", "tokens_out", "tokens_total", "postings", "batch_id",
    "attempt", "status_code", "detail",
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + "Z",
            "level": record.levelname.lower(),
            "logger": record.name,
        }
        for field in _EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if "event" not in payload:
            payload["event"] = record.getMessage()
        if record.exc_info:
            payload["error"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        fields = []
        for field in _EXTRA_FIELDS[1:]:
            value = getattr(record, field, None)
            if value is not None:
                fields.append(f"{field}={value}")
        head = f"{self.formatTime(record, '%H:%M:%S')} {record.levelname:<7} {record.getMessage()}"
        line = head + ("  " + " ".join(fields) if fields else "")
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


def configure_logging(level: str | None = None, fmt: str | None = None) -> logging.Logger:
    """Attach one handler to the ``scout`` logger. Safe to call more than once."""
    global _CONFIGURED
    logger = logging.getLogger(LOGGER_NAME)
    level = (level or os.environ.get("LOG_LEVEL") or "INFO").upper()
    fmt = (fmt or os.environ.get("LOG_FORMAT") or "json").lower()
    if _CONFIGURED:
        return logger
    # Logs go to stderr so a CLI's real output (a saved path, a summary) stays on stdout.
    handler = logging.StreamHandler(stream=sys.stderr)
    handler.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter())
    logger.addHandler(handler)
    logger.setLevel(getattr(logging, level, logging.INFO))
    logger.propagate = False
    _CONFIGURED = True
    return logger


def get_logger(name: str) -> logging.Logger:
    configure_logging()
    return logging.getLogger(f"{LOGGER_NAME}.{name}")


def log_event(logger: logging.Logger, event: str, *, level: int = logging.INFO,
              exc_info: bool = False, **fields: Any) -> None:
    """Log one structured event. ``event`` is the machine-readable verb."""
    logger.log(level, event, extra={"event": event, **fields}, exc_info=exc_info)


@contextmanager
def timed(logger: logging.Logger, event: str, **fields: Any) -> Iterator[dict[str, Any]]:
    """Time a block and log one event with ``latency_ms`` and ``outcome``.

    The yielded dict can be filled in by the caller (``outcome``, ``reason``,
    token counts) and is logged when the block exits.
    """
    extra: dict[str, Any] = {"outcome": "ok"}
    started = time.perf_counter()
    try:
        yield extra
    except Exception as exc:  # noqa: BLE001 - re-raised; this only records it
        extra.setdefault("outcome", "error")
        extra.setdefault("reason", type(exc).__name__)
        log_event(logger, event, level=logging.ERROR,
                  latency_ms=round((time.perf_counter() - started) * 1000), **fields, **extra)
        raise
    log_event(logger, event, latency_ms=round((time.perf_counter() - started) * 1000),
              **fields, **extra)
