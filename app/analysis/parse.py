"""Read a request and plan the search without asking a model.

Most requests a person types are one line in a shape everyone uses: a role, a comma,
a place. "Data Analyst, Bengaluru" needs no model to understand, and paying two model
calls (about four to six seconds) to rediscover the comma is the single largest waste
in a cold run. So this module reads that shape with rules, and hands back ``None`` the
moment anything is genuinely unclear, which puts the request back on the model path.
"""
from __future__ import annotations

import re
from typing import Any

from ..models import HiringRequest, SearchPlan
from .normalize import country_for_location

#: A role this vague needs a question before it needs a search plan.
GENERIC_ROLES = {"engineer", "developer", "analyst", "manager", "consultant", "designer",
                 "scientist", "specialist", "architect", "associate", "executive"}

#: Places that name a whole country (or a US state) rather than a hiring market.
COUNTRY_ONLY = {"india", "united states", "usa", "us", "uk", "united kingdom", "canada",
                "australia", "singapore", "germany", "france", "netherlands", "remote",
                "texas", "california", "new york", "florida", "washington", "illinois"}

#: Words that mean the person is asking a question rather than naming a search.
QUESTION_WORDS = ("?", " or ", "either", "should i", "compare", "versus", " vs ")

SPLIT = re.compile(r"\s*[,;]\s*|\s+in\s+|\s+at\s+", re.IGNORECASE)


def _clean(text: str) -> str:
    return " ".join((text or "").split()).strip(" .!?,")


def read_request(text: str) -> HiringRequest | None:
    """A role and a place, when the request states them plainly. Otherwise None."""
    raw = _clean(text)
    if not raw or len(raw) > 120:
        return None
    lowered = f" {raw.lower()} "
    if any(word in lowered for word in QUESTION_WORDS):
        return None
    parts = [part for part in SPLIT.split(raw) if part.strip()]
    if len(parts) < 2:
        return None
    role, location = _clean(parts[0]), _clean(parts[1])
    extra = _clean(" ".join(parts[2:])) or None
    if not role or not location:
        return None
    words = role.split()
    if not (1 <= len(words) <= 6):
        return None
    if role.lower() in GENERIC_ROLES:
        return None
    if location.lower() in COUNTRY_ONLY:
        return None
    return HiringRequest(role=role, location=location, extra_details=extra)


def plan_for(request: HiringRequest, default_country: str = "in",
             target_postings: int = 15) -> SearchPlan | None:
    """A search plan from the parsed request: the obvious titles, the stated place."""
    role = _clean(request.role)
    location = _clean(request.location)
    if not role or not location:
        return None
    country = country_for_location(location, default_country)
    variants = [role]
    for prefix in ("Senior ", "Junior "):
        candidate = f"{prefix}{role}"
        if candidate.lower() not in {v.lower() for v in variants}:
            variants.append(candidate)
    return SearchPlan(
        title_variants=variants[:4],
        location=location,
        country_code=country,
        date_range_days=30,
        target_postings=target_postings,
        rationale="read straight from the request: a role, a comma, a place",
    )


def hint_for(text: str, default_country: str = "in",
             target_postings: int = 15) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Both halves the graph needs, or None to fall back to the model."""
    request = read_request(text)
    if request is None:
        return None
    plan = plan_for(request, default_country=default_country, target_postings=target_postings)
    if plan is None:
        return None
    return request.model_dump(), plan.model_dump()
