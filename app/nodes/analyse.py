"""Step 4: analyse the market, in parallel batches, then merge deterministically."""
from __future__ import annotations

from typing import Any

from langgraph.types import Send

from ..analysis.skills import count_skills
from ..analysis.stats import compensation_stats, confidence_for, outlook_rule, volume_stats
from ..deps import Deps
from ..llm import LLMError
from ..models import BatchExtraction, Posting, ScoutState
from ..prompts import ANALYSE_SYSTEM
from .common import chunks


def make_analyse_fanout(deps: Deps):
    def fan_out(state: ScoutState) -> list[Send]:
        postings = state.get("postings", [])
        batches = chunks(postings, deps.settings.batch_size)
        return [
            Send("analyse_batch", {
                "batch_id": f"batch-{index + 1}",
                "postings": batch,
                "request": state.get("request", {}),
            })
            for index, batch in enumerate(batches)
        ]

    return fan_out


def make_analyse_batch_node(deps: Deps):
    def analyse_batch(payload: dict[str, Any]) -> dict[str, Any]:
        batch_id = payload.get("batch_id", "batch")
        postings = payload.get("postings", [])
        prompt_postings = [
            {"id": posting.get("id"), "title": posting.get("title"), "company": posting.get("company"),
             "location": posting.get("location"), "description": (posting.get("description") or "")[:4000]}
            for posting in postings
        ]
        try:
            extraction = deps.llm.structured(
                system=ANALYSE_SYSTEM,
                user=f"Batch {batch_id} with {len(prompt_postings)} postings. Extract skills and seniority for each id.",
                schema=BatchExtraction,
                context={"batch_id": batch_id, "postings": prompt_postings},
            )
            assert isinstance(extraction, BatchExtraction)
            record = extraction.model_dump()
        except (LLMError, AssertionError, Exception) as exc:  # noqa: BLE001
            record = {"batch_id": batch_id, "skills": {}, "seniority": {},
                      "notes": [f"batch {batch_id} fell back to no extraction ({type(exc).__name__})"]}
        return {"batch_extractions": [record]}

    return analyse_batch


def make_merge_node(deps: Deps):
    def merge_analysis(state: ScoutState) -> dict[str, Any]:
        postings = [Posting(**row) for row in state.get("postings", [])]
        plan = state.get("search_plan", {})
        country = plan.get("country_code", deps.settings.default_country)

        skill_lists: dict[str, list[str]] = {}
        for extraction in state.get("batch_extractions", []):
            for posting_id, skills in (extraction.get("skills") or {}).items():
                skill_lists.setdefault(posting_id, []).extend(skills or [])

        known_ids = {posting.id for posting in postings}
        skill_lists = {key: value for key, value in skill_lists.items() if key in known_ids}
        covered = len(skill_lists)
        total = max(covered, len(postings))

        volume = volume_stats(postings, state.get("fetch_stats", {}).get("postings_raw", len(postings)))
        compensation = compensation_stats(postings, country)
        skills = count_skills(skill_lists, total)
        outlook_label, outlook_reason = outlook_rule(volume, compensation, skills)

        return {
            "volume": volume,
            "compensation": compensation,
            "skill_stats": skills,
            "outlook": {"label": outlook_label, "reason": outlook_reason},
            "stage": "analysed",
        }

    return merge_analysis
