"""Run store: a small SQLite record of every run this process has handled.

Why it exists: the checkpointer keeps the graph's state, but nothing kept a record
of *runs* - what was asked, where it got to, how many postings it saw, how many
tokens it spent, whether it failed. That is the table an operator wants when a
reviewer says "my run did not finish", and it is the difference between an app
with a database and an app with a dictionary.

SQLite through the standard library, no ORM and no server. Point
``RUN_STORE=sqlite`` and ``RUN_STORE_PATH`` at a path on a disk that persists; on a
serverless host only ``/tmp`` is writable and it is per-instance, which is why the
default stays in memory and the deploy notes say so.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id       TEXT PRIMARY KEY,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    request_text TEXT NOT NULL,
    status       TEXT NOT NULL,          -- running | paused | finished | failed
    stage        TEXT,
    postings     INTEGER DEFAULT 0,
    tokens       INTEGER DEFAULT 0,
    model_calls  INTEGER DEFAULT 0,
    error        TEXT
);
CREATE INDEX IF NOT EXISTS runs_created_at ON runs (created_at DESC);
"""


class RunStore:
    """Thin, thread-safe wrapper. Every method is a single statement."""

    def __init__(self, path: str = ":memory:") -> None:
        self.path = path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    # -- writes ----------------------------------------------------------
    def create(self, run_id: str, request_text: str) -> None:
        now = _now()
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO runs (run_id, created_at, updated_at, request_text, status) "
                "VALUES (?, ?, ?, ?, 'running')",
                (run_id, now, now, request_text),
            )
            self._conn.commit()

    def update(self, run_id: str, *, status: str | None = None, stage: str | None = None,
               postings: int | None = None, tokens: int | None = None,
               model_calls: int | None = None, error: str | None = None) -> None:
        fields, values = [], []
        for column, value in (("status", status), ("stage", stage), ("postings", postings),
                              ("tokens", tokens), ("model_calls", model_calls), ("error", error)):
            if value is not None:
                fields.append(f"{column} = ?")
                values.append(value)
        if not fields:
            return
        fields.append("updated_at = ?")
        values.extend([_now(), run_id])
        with self._lock:
            self._conn.execute(f"UPDATE runs SET {', '.join(fields)} WHERE run_id = ?", values)
            self._conn.commit()

    # -- reads -----------------------------------------------------------
    def get(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        return dict(row) if row else None

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM runs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(row) for row in rows]

    def counts(self) -> dict[str, int]:
        with self._lock:
            total = self._conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
            finished = self._conn.execute(
                "SELECT COUNT(*) FROM runs WHERE status = 'finished'").fetchone()[0]
            failed = self._conn.execute(
                "SELECT COUNT(*) FROM runs WHERE status = 'failed'").fetchone()[0]
        return {"runs_total": total, "runs_finished": finished, "runs_failed": failed}

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
