"""Step 3a: plan the search, with a second pause for approval."""
from __future__ import annotations

from typing import Any

from ..analysis.normalize import country_for_location
from ..deps import Deps
from ..llm import LLMError
from ..logging import get_logger, log_event
from ..models import HiringRequest, ScoutState, SearchPlan
from ..prompts import PLAN_SYSTEM

VALID_COUNTRIES = {"in", "us", "gb", "au", "ca", "de", "fr", "nl", "sg", "nz"}


def _fallback_plan(request: dict[str, Any], country: str) -> SearchPlan:
    role = request.get("role") or "Analyst"
    return SearchPlan(
        title_variants=[role],
        location=request.get("location") or "India",
        country_code=country,
        date_range_days=30,
        target_postings=15,
        rationale="deterministic fallback plan",
    )


def make_plan_node(deps: Deps):
    def plan_search(state: ScoutState) -> dict[str, Any]:
        request = state.get("request", {})
        country = country_for_location(request.get("location", ""), deps.settings.default_country)
        errors: list[str] = []
        log = get_logger("node.plan")
        plan: SearchPlan | None = None
        if state.get("plan_hint"):
            try:
                plan = SearchPlan(**state["plan_hint"])
                log_event(log, "node.plan", run_id=state.get("run_id"), stage="planned",
                          outcome="deterministic",
                          detail=f"target={plan.target_postings} variants={len(plan.title_variants)}")
            except (TypeError, ValueError):
                plan = None
        if plan is None and state.get("cached_plan"):
            try:
                plan = SearchPlan(**state["cached_plan"])
                log_event(log, "node.plan", run_id=state.get("run_id"), stage="planned",
                          outcome="cached",
                          detail="plan reused from an identical search a moment ago")
            except (TypeError, ValueError):
                plan = None
        try:
            plan = plan or deps.llm.structured(
                system=PLAN_SYSTEM,
                user=(f"Role: {request.get('role')}\nLocation: {request.get('location')}\n"
                      f"Details: {request.get('extra_details') or 'none'}\n"
                      f"Country code hint: {country}"),
                schema=SearchPlan,
                context={"request": request, "country_code": country},
            )
            assert isinstance(plan, SearchPlan)
        except (LLMError, AssertionError, Exception) as exc:  # noqa: BLE001
            errors.append(f"plan: model planning failed, used the deterministic plan ({type(exc).__name__})")
            plan = _fallback_plan(request, country)

        # The country code is a fact about the location, not a judgement call.
        if plan.country_code.lower() not in VALID_COUNTRIES:
            plan.country_code = country
        plan.target_postings = max(15, min(plan.target_postings, deps.settings.max_postings))
        plan.date_range_days = max(7, min(plan.date_range_days, 180))
        if not plan.title_variants:
            plan.title_variants = [request.get("role") or "Analyst"]

        log_event(log, "node.plan", run_id=state.get("run_id"), stage="planned",
                  outcome="fallback" if errors else "model",
                  detail=(f"country={plan.country_code} variants={len(plan.title_variants)} "
                          f"target={plan.target_postings} days={plan.date_range_days}"))
        return {"search_plan": plan.model_dump(), "stage": "planned", "errors": errors}

    return plan_search


def make_plan_pause_node():
    def plan_pause(state: ScoutState) -> dict[str, Any]:
        from langgraph.types import interrupt

        payload = {
            "stage": "plan",
            "request": state.get("request", {}),
            "plan": state.get("search_plan", {}),
            "instruction": "Approve the search plan, or edit it, before any postings are fetched.",
        }
        resumed = interrupt(payload)
        if not isinstance(resumed, dict):
            resumed = {"approved": True}
        return {
            "plan_approved": bool(resumed.get("approved", True)),
            "search_plan": resumed.get("plan") or state.get("search_plan", {}),
            "plan_edited_by_user": bool(resumed.get("plan")),
            "stage": "plan_answered",
        }

    return plan_pause


def make_plan_apply_node():
    def plan_apply(state: ScoutState) -> dict[str, Any]:
        revisions = state.get("plan_revisions", 0)
        if state.get("plan_approved", True):
            return {"stage": "plan_approved"}
        return {"stage": "plan_rejected", "plan_revisions": revisions + 1}

    return plan_apply


def route_after_plan(state: ScoutState) -> str:
    if state.get("plan_approved", True):
        return "fetch_postings"
    if state.get("plan_revisions", 0) >= 1:
        return "fetch_postings"   # one revision only; then we go with what we have
    return "plan_search"


def make_broaden_node():
    def broaden(state: ScoutState) -> dict[str, Any]:
        plan = dict(state.get("search_plan", {}))
        attempts = state.get("broaden_attempts", 0) + 1
        variants = list(plan.get("title_variants", []))
        if attempts == 1:
            plan["title_variants"] = variants + [f"{variant} II" for variant in variants[:1]]
            plan["date_range_days"] = min(int(plan.get("date_range_days", 30)) * 2, 120)
            note = "broadened the title variants and doubled the date range"
        else:
            plan["location"] = plan.get("location", "")
            plan["date_range_days"] = min(int(plan.get("date_range_days", 30)) * 2, 180)
            note = "widened the date range again"
        return {"search_plan": plan, "broaden_attempts": attempts, "stage": "broadened",
                "errors": [f"broaden {attempts}: {note}"]}

    return broaden
