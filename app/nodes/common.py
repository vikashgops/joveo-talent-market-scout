"""Shared helpers for the nodes."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Iterable

from ..models import Posting

STOPWORDS = {"with", "from", "that", "this", "senior", "junior", "lead", "staff", "principal"}


def title_matches(title: str, variants: Iterable[str]) -> bool:
    """Is this posting title one of the titles we asked for?"""
    low = (title or "").lower()
    for variant in variants:
        variant = (variant or "").lower().strip()
        if not variant:
            continue
        if variant in low:
            return True
        words = [word for word in re.split(r"[^a-z0-9+]+", variant)
                 if len(word) > 3 and word not in STOPWORDS]
        if words and any(word in low for word in words):
            return True
    return False


def filter_relevant(postings: list[Posting], variants: list[str]) -> tuple[list[Posting], int]:
    kept = [posting for posting in postings if title_matches(posting.title, variants)]
    return kept, len(postings) - len(kept)


def sort_recent(postings: list[Posting]) -> list[Posting]:
    def key(posting: Posting) -> float:
        raw = (posting.created or "").replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(raw)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        except ValueError:
            return 0.0

    return sorted(postings, key=key, reverse=True)


def short(text: str, limit: int = 240) -> str:
    """One line, capped. Provider errors arrive as multi-kilobyte JSON blobs."""
    collapsed = " ".join(str(text or "").split())
    return collapsed if len(collapsed) <= limit else collapsed[: limit - 3].rstrip() + "..."


def chunks(items: list, size: int) -> list[list]:
    return [items[index:index + size] for index in range(0, len(items), size)]
