"""The jobs API as a LangChain tool.

The model decides which queries to run and when to stop; this tool only knows
how to talk to a provider and how to hand back postings plus a note about what
the provider could not do.
"""
from __future__ import annotations

from typing import Any

from langchain_core.tools import tool

from ..config import Settings
from ..logging import get_logger, log_event
from ..providers import JobProvider


def build_search_jobs(provider: JobProvider, settings: Settings):
    @tool
    def search_jobs(titles: list[str], location: str = "", country: str = "in",
                    days: int = 30, limit: int = 100) -> dict[str, Any]:
        """Search live job postings for one or more job titles in one location.

        Args:
            titles: Job titles to search for, as they appear in postings.
            location: City, region or country to search in. Empty means the whole country.
            country: Two-letter country code for the job board (in, us, gb, au, ca, de, fr, nl, sg).
            days: How many days back to search.
            limit: Maximum postings to return for this call.

        Returns the postings, the queries actually run, and any provider warnings.
        """
        capped = max(5, min(int(limit or 100), settings.max_postings))
        log = get_logger("provider")
        result = provider.search(
            titles=[t for t in titles if t] or [""],
            location=location or "",
            country=(country or settings.default_country).lower(),
            days=max(1, min(int(days or 30), 180)),
            limit=capped,
        )
        log_event(log, "provider.search", provider=provider.name, postings=len(result.postings),
                  outcome="ok" if result.postings else "empty",
                  detail=(f"titles={len(titles)} location={location or country} "
                          f"days={days} limit={capped} errors={len(result.errors)}"))
        return {
            "provider": provider.name,
            "count": len(result.postings),
            "postings": [posting.model_dump() for posting in result.postings],
            "queries": result.queries,
            "notes": result.notes,
            "errors": result.errors,
        }

    return search_jobs
