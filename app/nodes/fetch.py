"""Step 3b: fetch postings with the model driving the tool, then clean the pile."""
from __future__ import annotations

from typing import Any

from ..analysis.dedupe import dedupe
from ..deps import Deps
from ..logging import get_logger, log_event
from ..models import FetchStats, Posting, ScoutState
from ..prompts import FETCH_SYSTEM
from .common import filter_relevant, short, sort_recent


def make_fetch_node(deps: Deps):
    def fetch_postings(state: ScoutState) -> dict[str, Any]:
        plan = state.get("search_plan", {})
        request = state.get("request", {})
        errors: list[str] = []
        log = get_logger("node.fetch")

        run = deps.llm.tool_loop(
            system=FETCH_SYSTEM,
            user=(f"Plan: search for {plan.get('title_variants')} in {plan.get('location')} "
                  f"({plan.get('country_code')}), last {plan.get('date_range_days')} days, "
                  f"target {plan.get('target_postings')} postings. Role: {request.get('role')}."),
            tools=[deps.search_tool],
            context={"plan": plan},
            max_rounds=3,
        )

        raw = [Posting(**row) for row in run.get("postings", [])]
        errors.extend(run.get("errors", []))

        if not raw:
            # The model drives the tool, but a rate limit or a bad model day must not turn
            # into an empty brief: fall back to the same tool, called with the plan's own
            # titles, and say in the run notes that the search was run deterministically.
            try:
                fallback = deps.search_tool.invoke({
                    "titles": list(plan.get("title_variants") or [request.get("role") or "Analyst"])[:3],
                    "location": plan.get("location", ""),
                    "country": plan.get("country_code", "in"),
                    "days": plan.get("date_range_days", 30),
                    "limit": max(15, int(plan.get("target_postings") or 15)),
                })
                raw = [Posting(**row) for row in (fallback or {}).get("postings", [])]
                if raw:
                    run["queries"] = list(run.get("queries") or []) + list(fallback.get("queries") or [])
                    errors.append("fetch: the model did not drive the search tool, so the plan's "
                                  "titles were searched directly")
                    log_event(log, "node.fetch", run_id=state.get("run_id"), stage="fetched",
                              outcome="deterministic", postings=len(raw))
            except Exception as exc:  # noqa: BLE001 - an empty market is a valid outcome
                errors.append(f"fetch: fallback search failed ({type(exc).__name__})")

        relevant, irrelevant = filter_relevant(raw, plan.get("title_variants", []))
        relevant = sort_recent(relevant)
        kept, duplicates = dedupe(relevant)
        kept = kept[: deps.settings.max_postings]

        stats = FetchStats(
            queries_run=list(dict.fromkeys(run.get("queries", [])))[:12],
            postings_raw=len(raw),
            duplicates_removed=duplicates,
            irrelevant_removed=irrelevant,
            postings_kept=len(kept),
            provider=deps.provider.name,
            provider_notes=[],
            errors=[short(error) for error in errors[:8]],
            broaden_attempts=state.get("broaden_attempts", 0),
        )
        log_event(log, "node.fetch", run_id=state.get("run_id"), stage="fetched",
                  provider=deps.provider.name, postings=len(kept),
                  outcome="ok" if kept else "empty",
                  detail=(f"raw={len(raw)} duplicates={duplicates} irrelevant={irrelevant} "
                          f"errors={len(errors)} broaden_attempts={state.get('broaden_attempts', 0)}"))
        return {
            "postings": [posting.model_dump() for posting in kept],
            "fetch_stats": stats.model_dump(),
            "stage": "fetched",
            "errors": errors,
        }

    return fetch_postings


def route_after_fetch(state: ScoutState) -> str:
    settings_min = 12
    kept = len(state.get("postings", []))
    attempts = state.get("broaden_attempts", 0)
    if kept < settings_min and attempts < 2:
        return "broaden"
    return "analyse"
