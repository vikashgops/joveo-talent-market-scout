"""Job-board providers.

Both providers implement the same tiny interface so the graph never knows
which one is behind it. Adzuna is the primary source (the assessment's
recommendation, and the only one here with salary + location filtering).
Remotive is a keyless fallback so the app still runs end to end without an
Adzuna key; when it is used the brief says so in run notes.
"""
from __future__ import annotations

import html
import json
import re
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from .config import Settings
from .models import Posting


class ProviderError(RuntimeError):
    pass


@dataclass
class ProviderResult:
    postings: list[Posting] = field(default_factory=list)
    raw_count: int = 0
    queries: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class JobProvider(Protocol):
    name: str

    def search(self, *, titles: list[str], location: str, country: str,
               days: int, limit: int) -> ProviderResult: ...


def _strip_html(text: str | None) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _get_json(url: str, params: dict[str, Any], settings: Settings) -> dict[str, Any]:
    """GET with bounded retries. 429/5xx/timeouts are retried with backoff."""
    last_error = ""
    for attempt in range(settings.http_attempts):
        try:
            with httpx.Client(timeout=settings.http_timeout) as client:
                resp = client.get(url, params=params, headers={"Accept": "application/json"})
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code in (429, 500, 502, 503, 504):
                last_error = f"HTTP {resp.status_code} from {url.split('?')[0]}"
                time.sleep(min(2 ** attempt, 8))
                continue
            raise ProviderError(f"HTTP {resp.status_code} from {url.split('?')[0]}: {resp.text[:200]}")
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = f"{type(exc).__name__} calling {url.split('?')[0]}"
            time.sleep(min(2 ** attempt, 8))
    raise ProviderError(last_error or "request failed")


class AdzunaProvider:
    name = "adzuna"
    BASE = "https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"

    def __init__(self, settings: Settings) -> None:
        if not settings.adzuna_configured:
            raise ProviderError("Adzuna keys are not configured")
        self.settings = settings

    def search(self, *, titles: list[str], location: str, country: str,
               days: int, limit: int) -> ProviderResult:
        result = ProviderResult()
        per_page = min(self.settings.results_per_page, 50)
        # Titles are independent searches, so their page-1 calls go out together and a
        # later page is only fetched for the titles that still have results to give.
        # The cap keeps us inside what a free Adzuna key tolerates.
        active = list(dict.fromkeys(titles))
        page = 1
        while active and page <= 4 and len(result.postings) < limit:
            payloads = self._fetch_pages(active, page=page, location=location, country=country,
                                         days=days, per_page=per_page, errors=result.errors)
            still: list[str] = []
            for title in active:                    # title order, so the result is stable
                payload = payloads.get(title)
                if payload is None:
                    continue
                rows = payload.get("results", []) or []
                result.queries.append(f"{title} @ {location or country} (page {page})")
                for row in rows:
                    result.raw_count += 1
                    posting = self._to_posting(row)
                    if posting:
                        result.postings.append(posting)
                if len(rows) >= per_page and len(result.postings) < limit:
                    still.append(title)
            active = still
            page += 1
        predicted = sum(1 for p in result.postings if p.salary_period == "predicted")
        if predicted:
            result.notes.append(
                f"{predicted} postings had Adzuna *predicted* pay, not disclosed pay; "
                "excluded from the pay-disclosure share and from the salary distribution"
            )
        return result

    def _fetch_pages(self, titles: list[str], *, page: int, location: str, country: str,
                     days: int, per_page: int, errors: list[str]) -> dict[str, dict[str, Any]]:
        """One page for each title, in parallel, bounded by FETCH_CONCURRENCY."""
        def call(title: str) -> tuple[str, dict[str, Any]]:
            params = {
                "app_id": self.settings.adzuna_app_id,
                "app_key": self.settings.adzuna_app_key,
                "what": title,
                "results_per_page": per_page,
                "max_days_old": days,
                "sort_by": "date",
                "content-type": "application/json",
            }
            if location:
                params["where"] = location
            return title, _get_json(self.BASE.format(country=country, page=page), params, self.settings)

        payloads: dict[str, dict[str, Any]] = {}
        workers = max(1, min(self.settings.fetch_concurrency, len(titles)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(call, title): title for title in titles}
            for future in as_completed(futures):
                try:
                    name, payload = future.result()
                except ProviderError as exc:
                    errors.append(f"{futures[future]} (page {page}): {exc}")
                    continue
                payloads[name] = payload
        return payloads

    def _to_posting(self, row: dict[str, Any]) -> Posting | None:
        title = (row.get("title") or "").strip()
        if not title:
            return None
        predicted = str(row.get("salary_is_predicted", "0")) == "1"
        company = ((row.get("company") or {}).get("display_name") or "Unknown").strip()
        location = ((row.get("location") or {}).get("display_name") or "").strip()
        salary_min = row.get("salary_min")
        salary_max = row.get("salary_max")
        return Posting(
            id=str(row.get("id") or ""),
            title=title,
            company=company,
            location=location,
            description=_strip_html(row.get("description"))[:4000],
            url=row.get("redirect_url") or "",
            source=self.name,
            created=row.get("created"),
            salary_min=float(salary_min) if salary_min else None,
            salary_max=float(salary_max) if salary_max else None,
            salary_period="predicted" if predicted else ("year" if (salary_min or salary_max) else None),
            currency=None,  # resolved from country in the normaliser
        )


class RemotiveProvider:
    """Keyless fallback. Remote-only, so it is honest to say so in run notes."""
    name = "remotive"
    BASE = "https://remotive.com/api/remote-jobs"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def search(self, *, titles: list[str], location: str, country: str,
               days: int, limit: int) -> ProviderResult:
        result = ProviderResult(notes=["Remotive is remote-only and has no location filter; "
                                       "location relevance is checked by the agent, not the API"])
        seen: set[str] = set()

        def call(title: str) -> tuple[str, dict[str, Any]]:
            params = {"search": title, "limit": min(limit, 100)}
            return title, _get_json(self.BASE, params, self.settings)

        payloads: dict[str, dict[str, Any]] = {}
        workers = max(1, min(self.settings.fetch_concurrency, len(titles)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(call, title): title for title in titles}
            for future in as_completed(futures):
                try:
                    name, payload = future.result()
                except ProviderError as exc:
                    result.errors.append(f"{futures[future]}: {exc}")
                    continue
                payloads[name] = payload

        for title in titles:
            payload = payloads.get(title)
            if payload is None:
                continue
            rows = payload.get("jobs", []) or []
            result.queries.append(f"{title} (remote)")
            for row in rows:
                jid = str(row.get("id") or "")
                if jid in seen:
                    continue
                seen.add(jid)
                result.raw_count += 1
                result.postings.append(Posting(
                    id=jid,
                    title=(row.get("title") or "").strip(),
                    company=(row.get("company_name") or "Unknown").strip(),
                    location=(row.get("candidate_required_location") or "Remote").strip(),
                    description=_strip_html(row.get("description"))[:4000],
                    url=row.get("url") or "",
                    source=self.name,
                    created=row.get("publication_date"),
                    raw_salary=(row.get("salary") or "").strip() or None,
                ))
        return result


class FixtureProvider:
    """Offline provider: replays recorded or hand-built postings.

    Used by the tests, by the eval harness, and by the demo when no jobs key is
    configured. Every brief produced this way says so in its run notes.
    """
    name = "fixture"
    DATASETS = {"in": "in_data_analyst", "us": "us_engineer"}

    def __init__(self, settings: Settings, dataset: str | None = None) -> None:
        self.settings = settings
        self.dataset = dataset
        self.root = Path(__file__).resolve().parent.parent / "data" / "fixtures"

    def _load(self, country: str) -> dict[str, Any]:
        name = self.dataset or self.DATASETS.get((country or "in").lower(), "in_data_analyst")
        path = self.root / f"{name}.json"
        return json.loads(path.read_text())

    def search(self, *, titles: list[str], location: str, country: str,
               days: int, limit: int) -> ProviderResult:
        payload = self._load(country)
        rows = payload.get("postings", [])
        tokens = [t.lower() for t in titles if t]
        country_level = (location or "").strip().lower() in {"india", "us", "usa", "united states", "remote", ""}
        location_tokens = [] if country_level else [
            t for t in re.split(r"[,\s]+", (location or "").lower()) if len(t) > 2]
        result = ProviderResult(notes=[f"offline fixture dataset '{payload.get('dataset')}' "
                                       f"({payload.get('kind')}): {payload.get('note')}"])
        for row in rows:
            title_low = (row.get("title") or "").lower()
            if tokens and not any(token in title_low or title_low in token for token in tokens):
                continue
            if location_tokens:
                haystack = f"{row.get('location','')} {row.get('description','')}".lower()
                if not any(token in haystack for token in location_tokens):
                    continue
            result.postings.append(Posting(
                id=str(row.get("id")), title=row.get("title", ""), company=row.get("company", ""),
                location=row.get("location", ""), description=row.get("description", "")[:4000],
                url=row.get("url", ""), source=self.name, created=row.get("created"),
                raw_salary=row.get("raw_salary"),
            ))
            if len(result.postings) >= limit:
                break
        if not result.postings and location_tokens:
            # A fixture is a small recorded sample; say so instead of returning a silent empty.
            for row in rows:
                title_low = (row.get("title") or "").lower()
                if tokens and not any(token in title_low or title_low in token for token in tokens):
                    continue
                result.postings.append(Posting(
                    id=str(row.get("id")), title=row.get("title", ""), company=row.get("company", ""),
                    location=row.get("location", ""), description=row.get("description", "")[:4000],
                    url=row.get("url", ""), source=self.name, created=row.get("created"),
                    raw_salary=row.get("raw_salary"),
                ))
                if len(result.postings) >= limit:
                    break
            if result.postings:
                result.notes.append(
                    f"no postings in this fixture matched '{location}', so the national set was returned instead")
        result.raw_count = len(result.postings)
        result.queries.append(f"{titles[0] if titles else ''} @ {location} (fixture)")
        return result


def get_provider(settings: Settings) -> JobProvider:
    choice = settings.jobs_provider
    if choice == "fixture":
        return FixtureProvider(settings)
    if choice == "adzuna":
        return AdzunaProvider(settings)
    if choice == "remotive":
        return RemotiveProvider(settings)
    if settings.adzuna_configured:
        return AdzunaProvider(settings)
    return FixtureProvider(settings)


def provider_status(settings: Settings) -> dict[str, Any]:
    provider = get_provider(settings)
    return {
        "provider": provider.name,
        "adzuna_configured": settings.adzuna_configured,
        "degraded": provider.name != "adzuna",
        "note": None if provider.name == "adzuna" else
        ("Running on the offline fixture dataset. Add ADZUNA_APP_ID and ADZUNA_APP_KEY for live postings, "
         "or set JOBS_PROVIDER=remotive for the keyless remote-only fallback."),
    }
