"""Step 1: intake the hiring request."""
from __future__ import annotations

import re
from typing import Any

from ..analysis.parse import hint_for
from ..deps import Deps
from ..llm import LLMError
from ..logging import get_logger, log_event
from ..models import HiringRequest, RequestParse, ScoutState
from ..prompts import INTAKE_SYSTEM

GENERIC_ROLES = {"engineer", "developer", "analyst", "manager", "consultant", "designer",
                 "scientist", "specialist", "architect", "associate", "executive"}

US_STATES = {"texas", "california", "new york", "florida", "washington", "illinois", "georgia",
             "arizona", "colorado", "massachusetts", "ohio", "michigan", "virginia", "oregon",
             "pennsylvania", "new jersey", "north carolina", "tennessee", "maryland"}

COUNTRY_WORDS = {"india", "united states", "usa", "us", "uk", "united kingdom", "canada",
                 "australia", "singapore", "germany", "france", "netherlands"}


def deterministic_ambiguities(request: HiringRequest) -> list[str]:
    """Rules that catch the ambiguities a model sometimes misses."""
    ambiguities: list[str] = []
    role = (request.role or "").strip().lower()
    location = (request.location or "").strip().lower()

    if not role:
        ambiguities.append("the role")
    elif role in GENERIC_ROLES:
        ambiguities.append(f"which kind of {role}")

    if not location:
        ambiguities.append("the location")
    elif location in COUNTRY_WORDS:
        ambiguities.append(f"which city or region in {request.location}")
    elif location in US_STATES:
        ambiguities.append(f"which city or metro area in {request.location}")

    return ambiguities


def _fallback_parse(text: str) -> HiringRequest:
    parts = re.split(r"[,;]| in | at ", (text or "").strip(), maxsplit=1)
    role = parts[0].strip(" .") if parts else (text or "").strip()
    location = parts[1].strip(" .") if len(parts) > 1 else ""
    return HiringRequest(role=role, location=location)


def make_intake_node(deps: Deps):
    def intake(state: ScoutState) -> dict[str, Any]:
        text = state.get("request_text", "")
        errors: list[str] = []
        log = get_logger("node.intake")
        # A role, a comma and a place needs no model call: the rules read it, and the
        # plan comes with it, which is most of the pause's latency gone.
        hint = hint_for(text, default_country=deps.settings.default_country,
                        target_postings=15)
        if hint is not None:
            request_dict, plan_dict = hint
            request = HiringRequest(**request_dict)
            log_event(log, "node.intake", run_id=state.get("run_id"), stage="intake",
                      outcome="deterministic",
                      detail=f"role={request.role!r} location={request.location!r} ambiguities=0")
            return {
                "request": request.model_dump(),
                "ambiguities": deterministic_ambiguities(request),
                "plan_hint": plan_dict,
                "stage": "intake",
                "errors": [],
            }
        try:
            parsed = deps.llm.structured(system=INTAKE_SYSTEM, user=text, schema=RequestParse,
                                         context={"request_text": text})
            assert isinstance(parsed, RequestParse)
            request = parsed.request
            model_ambiguities = list(parsed.ambiguities)
        except (LLMError, AssertionError, Exception) as exc:  # noqa: BLE001 - degrade, never crash
            errors.append(f"intake: model parse failed, used the deterministic reader ({type(exc).__name__})")
            request = _fallback_parse(text)
            model_ambiguities = []

        ambiguities: list[str] = []
        for item in model_ambiguities + deterministic_ambiguities(request):
            cleaned = (item or "").strip()
            if cleaned and cleaned.lower() not in {existing.lower() for existing in ambiguities}:
                ambiguities.append(cleaned)

        log_event(log, "node.intake", run_id=state.get("run_id"), stage="intake",
                  outcome="fallback" if errors else "model",
                  detail=f"role={request.role!r} location={request.location!r} ambiguities={len(ambiguities[:3])}")
        return {
            "request": request.model_dump(),
            "ambiguities": ambiguities[:3],
            "stage": "intake",
            "errors": errors,
        }

    return intake


def route_after_intake(state: ScoutState) -> str:
    return "clarify_questions" if state.get("ambiguities") else "plan_search"
