"""Access control for a public demo: one shared secret, and a per-IP rate limit.

The app spends model quota on every run, so an unauthenticated public URL is a way
for a stranger to drain someone else's key. Two cheap controls:

- **A shared secret.** When ``DEMO_ACCESS_TOKEN`` is set, every endpoint that starts
  or advances a run requires the token, either as an ``X-Demo-Token`` header or as
  ``?k=`` on the page (the UI moves it into session storage and sends the header).
  Comparison is constant time. When the variable is unset the gate is off, which is
  what local development and the test suite use.
- **A per-IP rate limit and a concurrency cap.** A sliding window of requests per
  minute, plus a ceiling on runs in flight, so one client cannot queue twenty runs.

This is deliberately not a user system: no accounts, no sessions, no passwords. It
is the smallest thing that makes a shared link safe to hand to a reviewer, and the
deploy notes say plainly what it is not.
"""
from __future__ import annotations

import hmac
import threading
import time
from collections import deque
from typing import Deque

from fastapi import HTTPException, Request


def token_ok(expected: str | None, provided: str | None) -> bool:
    """Constant-time comparison, and no gate at all when no token is configured."""
    if not expected:
        return True
    if not provided:
        return False
    return hmac.compare_digest(expected, provided)


def provided_token(request: Request) -> str | None:
    header = request.headers.get("x-demo-token")
    if header:
        return header
    return request.query_params.get("k")


class RateLimiter:
    """Sliding-window limiter, per key (an IP address), in process memory."""

    def __init__(self, per_minute: int = 20) -> None:
        self.per_minute = per_minute
        self._hits: dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> tuple[bool, int]:
        if self.per_minute <= 0:
            return True, 0
        now = time.monotonic()
        window = 60.0
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] > window:
                hits.popleft()
            if len(hits) >= self.per_minute:
                retry_after = max(1, int(window - (now - hits[0])))
                return False, retry_after
            hits.append(now)
            return True, 0


class ConcurrencyGate:
    """A ceiling on runs in flight, so a shared link cannot queue unbounded work."""

    def __init__(self, limit: int = 3) -> None:
        self.limit = limit
        self._active = 0
        self._lock = threading.Lock()

    def acquire(self) -> bool:
        with self._lock:
            if self.limit > 0 and self._active >= self.limit:
                return False
            self._active += 1
            return True

    def release(self) -> None:
        with self._lock:
            self._active = max(0, self._active - 1)

    @property
    def active(self) -> int:
        with self._lock:
            return self._active


def client_ip(request: Request) -> str:
    """The caller's IP, honouring one proxy hop (a host terminates TLS for us)."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def guard(request: Request, *, expected_token: str | None, limiter: RateLimiter) -> None:
    """Raise 401 or 429 before any work is done."""
    if not token_ok(expected_token, provided_token(request)):
        raise HTTPException(status_code=401, detail="this demo needs an access token")
    allowed, retry_after = limiter.allow(client_ip(request))
    if not allowed:
        raise HTTPException(status_code=429, detail="too many requests",
                            headers={"Retry-After": str(retry_after)})
