"""Salary and location normalisation.

Pay arrives in four shapes: Adzuna annual figures, free text like
"$45 - $55 an hour" or "12-15 LPA", hourly/daily/monthly rates, and nothing at
all. Everything is converted to one annual figure in one currency *before* any
statistic is computed, and the conversion is recorded so the brief can show it.
"""
from __future__ import annotations

import re
from typing import Iterable

from ..models import Posting

ANNUALISE = {"hour": 2080.0, "day": 260.0, "week": 52.0, "month": 12.0, "year": 1.0}

COUNTRY_CURRENCY = {
    "in": "INR", "us": "USD", "gb": "GBP", "au": "AUD", "ca": "CAD",
    "sg": "SGD", "de": "EUR", "fr": "EUR", "nl": "EUR", "nz": "NZD",
}

PERIOD_PATTERNS = [
    ("hour", r"\b(per\s+hour|an\s+hour|/\s*hr|hourly|per\s+hr)\b"),
    ("day", r"\b(per\s+day|a\s+day|/\s*day|daily|per\s+diem)\b"),
    ("month", r"\b(per\s+month|a\s+month|/\s*month|monthly|pcm|per\s+month)\b"),
    ("year", r"\b(per\s+annum|a\s+year|per\s+year|/\s*yr|/\s*year|annual|annually|p\.a\.|lpa|lakhs?\s+per\s+annum)\b"),
]

CURRENCY_PATTERNS = [
    ("INR", r"(₹|\brs\.?\b|\binr\b|\brupees?\b)"),
    ("USD", r"(\$|\busd\b|\bdollars?\b)"),
    ("GBP", r"(£|\bgbp\b|\bpounds?\b)"),
    ("EUR", r"(€|\beur\b|\beuros?\b)"),
    ("AUD", r"(\baud\b)"),
    ("CAD", r"(\bcad\b)"),
    ("SGD", r"(\bsgd\b)"),
]

NUMBER = r"(\d[\d,\.]*)\s*(k|lpa|lakh|lakhs|cr|crore|m)?"


def detect_period(text: str) -> str | None:
    low = text.lower()
    for period, pattern in PERIOD_PATTERNS:
        if re.search(pattern, low):
            return period
    return None


def detect_currency(text: str, country: str | None = None) -> str | None:
    low = text.lower()
    for code, pattern in CURRENCY_PATTERNS:
        if re.search(pattern, low):
            return code
    if country:
        return COUNTRY_CURRENCY.get(country.lower())
    return None


def _to_number(raw: str, suffix: str | None) -> float | None:
    raw = raw.replace(",", "").strip()
    try:
        value = float(raw)
    except ValueError:
        return None
    suffix = (suffix or "").lower()
    if suffix == "k":
        value *= 1_000
    elif suffix in ("lpa", "lakh", "lakhs"):
        value *= 100_000
    elif suffix in ("cr", "crore"):
        value *= 10_000_000
    elif suffix == "m":
        value *= 1_000_000
    return value


def parse_salary_text(text: str, country: str | None = None,
                      require_period: bool = False) -> tuple[float | None, float | None, str | None, str | None]:
    """Return (min, max, period, currency) from a free-text salary string.

    require_period=True is for prose: a number in a job description ("2-4 years")
    is not a salary unless the text actually says what period it is paid over.
    """
    if not text:
        return None, None, None, None
    period = detect_period(text)
    currency = detect_currency(text, country)
    matches = list(re.finditer(NUMBER, text.lower()))
    # A shared multiplier applies to bare numbers too: "18 - 23 LPA" means 18 lakh and 23 lakh.
    shared_multiplier = None
    for match in matches:
        suffix = (match.group(2) or "").lower()
        if suffix in ("lpa", "lakh", "lakhs"):
            shared_multiplier = 100_000
            break
        if suffix in ("cr", "crore"):
            shared_multiplier = 10_000_000
            break
        if suffix == "k":
            shared_multiplier = 1_000

    numbers = []
    for match in matches:
        suffix = (match.group(2) or "").lower()
        value = _to_number(match.group(1), suffix)
        if value is None or value <= 0:
            continue
        if not suffix and shared_multiplier:
            value *= shared_multiplier
        numbers.append(value)
    if not numbers:
        return None, None, period, currency
    if period is None:
        if require_period:
            return None, None, None, currency
        # A bare big number is almost always annual; a small one is usually hourly.
        biggest = max(numbers)
        period = "year" if biggest >= 20_000 else "hour"
    return min(numbers), max(numbers), period, currency


def annualise(value: float | None, period: str | None) -> float | None:
    if value is None:
        return None
    factor = ANNUALISE.get((period or "year").lower())
    if factor is None:
        return None
    return round(value * factor, 2)


def posting_annual_range(posting: Posting, country: str | None = None) -> tuple[float | None, float | None, str | None, str]:
    """Resolve one posting to an annual (low, high, currency, source-of-value)."""
    period = posting.salary_period
    currency = posting.currency or detect_currency(posting.description or "", country)
    low, high = posting.salary_min, posting.salary_max

    if posting.raw_salary:
        text_low, text_high, text_period, text_currency = parse_salary_text(posting.raw_salary, country)
        if text_low is not None:
            low, high = text_low, text_high if text_high is not None else text_low
            period = period or text_period
            currency = currency or text_currency
            source = "description_text"
        else:
            source = "none"
    elif low is not None or high is not None:
        source = "structured"
    else:
        # Last resort: a pay sentence inside the description.
        text_low, text_high, text_period, text_currency = parse_salary_text(
            posting.description or "", country, require_period=True)
        if text_low is not None and text_period in ANNUALISE and text_currency and text_low >= 100:
            low, high = text_low, text_high if text_high is not None else text_low
            period = text_period
            currency = currency or text_currency
            source = "description_text"
        else:
            return None, None, currency, "none"

    if period == "predicted":
        return None, None, currency, "predicted"
    currency = currency or (COUNTRY_CURRENCY.get((country or "us").lower(), "USD"))
    return annualise(low, period), annualise(high, period), currency, source


def country_for_location(location: str, fallback: str = "in") -> str:
    """Map a location string to an Adzuna country code."""
    low = (location or "").lower()
    table = {
        "in": ["india", "bangalore", "bengaluru", "mumbai", "delhi", "hyderabad", "pune", "chennai",
               "kolkata", "noida", "gurgaon", "gurugram", "ahmedabad", "jaipur", "kochi", "karnataka"],
        "us": ["united states", "usa", "u.s.", "texas", "california", "new york", "seattle", "austin",
               "boston", "chicago", "remote us", "san francisco", "atlanta", "dallas", "houston"],
        "gb": ["united kingdom", "uk", "london", "manchester", "england", "scotland", "leeds"],
        "au": ["australia", "sydney", "melbourne", "brisbane"],
        "ca": ["canada", "toronto", "vancouver", "montreal"],
        "sg": ["singapore"],
        "de": ["germany", "berlin", "munich"],
        "fr": ["france", "paris"],
        "nl": ["netherlands", "amsterdam"],
    }
    for code, needles in table.items():
        if any(needle in low for needle in needles):
            return code
    return fallback


def merge_ranges(ranges: Iterable[tuple[float | None, float | None]]) -> list[float]:
    """Midpoints of the disclosed annual ranges."""
    points = []
    for low, high in ranges:
        if low is None and high is None:
            continue
        if low is not None and high is not None:
            points.append((low + high) / 2)
        else:
            points.append(low if low is not None else high)  # type: ignore[arg-type]
    return points
