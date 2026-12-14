"""The jobs search as a plain function, so it can be exposed more than once.

The graph reaches this through a LangChain tool; an MCP server reaches it through
``scripts/mcp_server.py``. Both go through the same provider interface, the same caps
and the same structured log line, so a second front door cannot behave differently
from the first.
"""
from __future__ import annotations

from typing import Any

from .config import Settings
from .logging import get_logger, log_event
from .providers import get_provider


def search_jobs(titles: list[str], location: str = "", country: str = "in",
                days: int = 30, limit: int = 50, settings: Settings | None = None) -> dict[str, Any]:
    """Search live job postings for one or more titles in one place.

    Args:
        titles: Job titles to search for, as they appear in postings.
        location: City, region or country. Empty means the whole country.
        country: Two-letter country code for the job board (in, us, gb, au, ca, de, fr, nl, sg).
        days: How many days back to search.
        limit: Maximum postings to return.

    Returns the postings, the queries actually run, and any provider notes or errors.
    """
    settings = settings or Settings.load()
    provider = get_provider(settings)
    capped = max(5, min(int(limit or 50), settings.max_postings))
    result = provider.search(
        titles=[title for title in titles if title] or [""],
        location=location or "",
        country=(country or settings.default_country).lower(),
        days=max(1, min(int(days or 30), 180)),
        limit=capped,
    )
    log_event(get_logger("mcp"), "mcp.search_jobs", provider=provider.name,
              postings=len(result.postings), outcome="ok" if result.postings else "empty",
              detail=f"titles={len(titles)} location={location or country} limit={capped}")
    return {
        "provider": provider.name,
        "count": len(result.postings),
        "postings": [posting.model_dump() for posting in result.postings],
        "queries": result.queries,
        "notes": result.notes,
        "errors": result.errors,
    }
