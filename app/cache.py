"""A short-lived cache for finished briefs.

Two identical searches inside the TTL return the first brief instead of spending
another run, and the page says when a brief came from cache. It is deliberately
small and in-process: the point is to make a repeat click instant on a demo, not
to be a shared cache across instances. Keyed by the request text, the resume
payload the user approved, the jobs provider and the model, so a different plan
or a different mode can never be served the wrong brief.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class CachedBrief:
    snapshot: dict[str, Any]
    stored_at: float
    source_run_id: str
    elapsed_seconds: float

    @property
    def age_seconds(self) -> float:
        return time.monotonic() - self.stored_at


@dataclass
class BriefCache:
    ttl_seconds: int = 600
    max_entries: int = 32
    _items: dict[str, CachedBrief] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    hits: int = 0
    misses: int = 0
    stores: int = 0

    @property
    def enabled(self) -> bool:
        return self.ttl_seconds > 0

    def get(self, key: str) -> CachedBrief | None:
        if not self.enabled:
            return None
        with self._lock:
            item = self._items.get(key)
            if item is None:
                self.misses += 1
                return None
            if item.age_seconds > self.ttl_seconds:
                self._items.pop(key, None)
                self.misses += 1
                return None
            self.hits += 1
            return item

    def put(self, key: str, snapshot: dict[str, Any], *, source_run_id: str,
            elapsed_seconds: float) -> None:
        if not self.enabled:
            return
        with self._lock:
            if key not in self._items and len(self._items) >= self.max_entries:
                oldest = min(self._items, key=lambda k: self._items[k].stored_at)
                self._items.pop(oldest, None)
            self._items[key] = CachedBrief(snapshot=dict(snapshot), stored_at=time.monotonic(),
                                           source_run_id=source_run_id,
                                           elapsed_seconds=float(elapsed_seconds))
            self.stores += 1

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self.enabled,
                "ttl_seconds": self.ttl_seconds,
                "entries": len(self._items),
                "hits": self.hits,
                "misses": self.misses,
                "stores": self.stores,
            }
