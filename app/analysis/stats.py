"""Statistics and the rules that turn them into words.

Every number the brief shows is computed here. Nothing in this module calls a
model, which is the point: the same postings always produce the same figures.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from ..models import Posting
from .dedupe import _parse_date
from .normalize import merge_ranges, posting_annual_range

MIN_POSTINGS_FOR_BAND = 5      # below this we refuse to publish a percentile band
MIN_POSTINGS_FOR_SKILL = 3     # below this a skill is noise
CONFIDENCE_HIGH_N = 15         # High: 15+ postings AND at least half the pool
CONFIDENCE_MEDIUM_N = 5        # Medium: 5+ postings
CONFIDENCE_HIGH_SHARE = 0.5


def percentile(values: list[float], q: float) -> float | None:
    """Linear interpolation between closest ranks (the standard definition)."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * q
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _normalise_company(name: str) -> str:
    text = (name or "Unknown").strip()
    for suffix in (" Inc.", " Inc", " LLC", " Ltd", " Ltd.", " Limited", " GmbH", " Pvt Ltd", " Pvt. Ltd.", " Corp", " Corporation", " Co."):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
    return text.strip() or "Unknown"


def volume_stats(postings: list[Posting], discovered: int) -> dict:
    now = datetime.now(timezone.utc)
    ages: list[float] = []
    last_7 = last_30 = 0
    employers: dict[str, int] = {}

    for posting in postings:
        employers[_normalise_company(posting.company)] = employers.get(_normalise_company(posting.company), 0) + 1
        created = _parse_date(posting.created)
        if created:
            age_days = (now - created).total_seconds() / 86400
            ages.append(age_days)
            if age_days <= 7:
                last_7 += 1
            if age_days <= 30:
                last_30 += 1

    top = sorted(employers.items(), key=lambda item: (-item[1], item[0]))[:8]
    return {
        "postings_analysed": len(postings),
        "postings_discovered": discovered,
        "posted_last_7_days": last_7,
        "posted_last_30_days": last_30,
        "median_age_days": round(percentile(ages, 0.5), 1) if ages else None,
        "distinct_employers": len(employers),
        "top_employers": [{"company": name, "postings": count} for name, count in top],
    }


def compensation_stats(postings: list[Posting], country: str) -> dict:
    midpoints: list[float] = []
    currencies: list[str] = []
    converted: dict[str, int] = {}
    predicted = 0

    for posting in postings:
        low, high, currency, source = posting_annual_range(posting, country)
        if source == "predicted":
            predicted += 1
            continue
        if low is None and high is None:
            continue
        currencies.append(currency or "USD")
        period = (posting.salary_period or "year").lower()
        converted[period] = converted.get(period, 0) + 1
        midpoints.extend(merge_ranges([(low, high)]))

    total = len(postings)
    currency = max(set(currencies), key=currencies.count) if currencies else "USD"
    n = len(midpoints)
    result = {
        "currency": currency,
        "period": "year",
        "postings_disclosed": n,
        "postings_total": total,
        "share_disclosed": round(n / total, 3) if total else 0.0,
        "median": round(percentile(midpoints, 0.5)) if n else None,
        "p25": round(percentile(midpoints, 0.25)) if n else None,
        "p75": round(percentile(midpoints, 0.75)) if n else None,
        "minimum": round(min(midpoints)) if n else None,
        "maximum": round(max(midpoints)) if n else None,
        "converted_periods": converted,
        "note": None,
    }
    if predicted:
        result["note"] = f"{predicted} postings had estimated rather than disclosed pay and were excluded"
    if n and n < MIN_POSTINGS_FOR_BAND:
        result["note"] = ((result["note"] + "; ") if result["note"] else "") + (
            f"only {n} disclosed salaries, below the {MIN_POSTINGS_FOR_BAND}-posting floor, so no band is published"
        )
    return result


def confidence_for(evidence_count: int, pool: int) -> tuple[str, str]:
    """Assign the confidence tag from evidence, never from the model's opinion."""
    share = (evidence_count / pool) if pool else 0.0
    if evidence_count >= CONFIDENCE_HIGH_N and share >= CONFIDENCE_HIGH_SHARE:
        return "High", f"{evidence_count} of {pool} postings support it ({share:.0%} of the pool)"
    if evidence_count >= CONFIDENCE_MEDIUM_N:
        return "Medium", f"{evidence_count} of {pool} postings support it ({share:.0%} of the pool)"
    return "Low", f"only {evidence_count} of {pool} postings support it, directional only"


def money_text(value: float | int | None, currency: str | None = None) -> str:
    """A pay figure a person can read: Indian grouping for INR, grouped otherwise.

    1750000 is a number; "INR 17,50,000" is a salary. The brief's prose and its tables
    both go through here so the two can never disagree about how pay is written.
    """
    if value is None:
        return "not published"
    amount = int(round(float(value)))
    code = (currency or "").strip()
    if code.upper() == "INR":
        text = f"{amount:,}"                       # western grouping first
        head, _, tail = text.rpartition(",")       # then regroup the head Indian-style
        if len(head.replace(",", "")) > 3:
            digits = head.replace(",", "")
            head = f"{digits[:-2]},{digits[-2:]}"
        return f"INR {head},{tail}" if tail else f"INR {head}"
    return f"{code} {amount:,}".strip()


def salary_band_text(stats: dict) -> str:
    if not stats.get("median") or stats["postings_disclosed"] < MIN_POSTINGS_FOR_BAND:
        return "too few disclosed salaries to publish a band"
    return (f"{money_text(stats['p25'], stats['currency'])} to "
            f"{money_text(stats['p75'], stats['currency'])} "
            f"(median {money_text(stats['median'], stats['currency'])}; "
            f"n={stats['postings_disclosed']})")


def outlook_rule(volume: dict, comp: dict, skills: list[dict]) -> tuple[str, str]:
    """A written-down rule over the computed numbers, not a model's mood."""
    analysed = volume.get("postings_analysed", 0)
    employers = volume.get("distinct_employers", 0)
    disclosure = comp.get("share_disclosed", 0.0)
    concentration = 0.0
    if volume.get("top_employers") and analysed:
        top_five = sum(row["postings"] for row in volume["top_employers"][:5])
        concentration = top_five / analysed

    if analysed < 15 or employers <= 5:
        return "Hard to fill", (f"thin market signal: {analysed} postings from {employers} employers, "
                                "which usually means scarce supply or a niche role")
    if concentration >= 0.5 or (comp.get("postings_disclosed", 0) < MIN_POSTINGS_FOR_BAND and analysed > 40):
        return "Competitive", (f"{employers} employers chasing the same profile, with {concentration:.0%} of postings "
                               f"from the top five; pay and ad quality decide")
    if analysed >= 40 and employers >= 20:
        return "Favourable", (f"{analysed} postings across {employers} employers, so supply of roles is broad "
                              f"and {disclosure:.0%} of postings disclose pay")
    return "Competitive", (f"{analysed} postings across {employers} employers: enough activity to compete on "
                           f"pay and clarity, not enough to call it easy")
