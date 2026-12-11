"""Deduplication.

The same job appears on several sources and under several query variants.
Fingerprint first (title + company), then fuzzy title match inside the same
company, and only count a match inside a 60-day window - the same shape
Lightcast describes for cross-source dedupe.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

from ..models import Posting

_NOISE = re.compile(r"\b(senior|sr|junior|jr|lead|staff|principal|ii|iii|i|intern|internship|contract|remote)\b")
_PUNCT = re.compile(r"[^a-z0-9 ]")


_LEGAL = (" inc", " inc.", " llc", " ltd", " ltd.", " limited", " gmbh", " corp", " corporation",
          " co.", " pvt ltd", " pvt. ltd.", " private limited")


def _norm_company(name: str) -> str:
    text = (name or "").lower().strip()
    for suffix in _LEGAL:
        if text.endswith(suffix):
            text = text[: -len(suffix)]
    return _norm(text)


def _norm(text: str) -> str:
    text = (text or "").lower()
    text = _PUNCT.sub(" ", text)
    text = _NOISE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = value.replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.fromisoformat(raw) if fmt is None else datetime.strptime(value[:19], fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            continue
    return None


def dedupe(postings: list[Posting], window_days: int = 60) -> tuple[list[Posting], int]:
    """Return (kept, removed_count). Keeps the record with the longest description."""
    kept: list[Posting] = []
    index: dict[tuple[str, str], list[int]] = {}
    removed = 0

    for posting in postings:
        title_key = _norm(posting.title)
        company_key = _norm_company(posting.company)
        bucket = index.setdefault((company_key, title_key), [])

        duplicate_of = None
        for position in bucket:
            candidate = kept[position]
            created_new = _parse_date(posting.created)
            created_old = _parse_date(candidate.created)
            if created_new and created_old:
                if abs((created_new - created_old).days) > window_days:
                    continue
            duplicate_of = position
            break

        if duplicate_of is None:
            for (company, other_title), positions in index.items():
                if company != company_key or not positions:
                    continue
                if SequenceMatcher(None, title_key, other_title).ratio() < 0.92:
                    continue
                candidate = kept[positions[0]]
                created_new = _parse_date(posting.created)
                created_old = _parse_date(candidate.created)
                if created_new and created_old and abs((created_new - created_old).days) > window_days:
                    continue
                duplicate_of = positions[0]
                break

        if duplicate_of is None:
            index.setdefault((company_key, title_key), []).append(len(kept))
            kept.append(posting)
        else:
            removed += 1
            existing = kept[duplicate_of]
            if len(posting.description or "") > len(existing.description or ""):
                kept[duplicate_of] = posting

    return kept, removed
