"""Step 4: analyse the market, in parallel batches, then merge deterministically."""
from __future__ import annotations

import json
from typing import Any

from langgraph.types import Send

from ..analysis.skills import count_skills
from ..analysis.stats import compensation_stats, confidence_for, outlook_rule, volume_stats
from ..deps import Deps
from ..llm import LLMError
from ..logging import get_logger, log_event
from ..models import BatchExtraction, Posting, ScoutState
from ..prompts import ANALYSE_SYSTEM
from .common import chunks

#: Characters of each posting description sent to the model. Real postings run
#: 800-2000 characters after HTML stripping; the cap keeps a 20-posting batch
#: inside a few thousand tokens while leaving the requirements section intact.
DESCRIPTION_CHARS = 2500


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
        log = get_logger("node.analyse")
        # The posting text has to be in the prompt itself: `context` is for the
        # deterministic stub, and a live model only sees what is in `user`.
        lines = [
            json.dumps({"id": posting["id"], "title": posting["title"], "company": posting["company"],
                        "location": posting["location"],
                        "description": (posting["description"] or "")[:DESCRIPTION_CHARS]},
                       ensure_ascii=False)
            for posting in prompt_postings
        ]
        user = (
            f"Batch {batch_id}: {len(prompt_postings)} postings, one JSON object per line below.\n"
            "Return an entry for every posting id you were given, in both `skills` and `seniority`. "
            "A posting that names no specific skills gets an empty list, never a missing key.\n\n"
            + "\n".join(lines)
        )
        try:
            extraction = deps.llm.structured(
                system=ANALYSE_SYSTEM,
                user=user,
                schema=BatchExtraction,
                context={"batch_id": batch_id, "postings": prompt_postings},
            )
            assert isinstance(extraction, BatchExtraction)
            record = extraction.model_dump()
        except (LLMError, AssertionError, Exception) as exc:  # noqa: BLE001
            record = {"batch_id": batch_id, "skills": {}, "seniority": {},
                      "notes": [f"batch {batch_id} fell back to no extraction ({type(exc).__name__})"]}
        log_event(log, "node.analyse", run_id=payload.get("run_id"), node="analyse_batch",
                  batch_id=batch_id, postings=len(postings),
                  outcome="extracted" if (record.get("skills") or {}) else "empty",
                  detail=f"ids_with_skills={len(record.get('skills') or {})}")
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

        log_event(get_logger("node.merge"), "node.merge", run_id=state.get("run_id"),
                  stage="analysed", postings=len(postings),
                  detail=(f"covered={covered} skills={len(skills)} "
                          f"employers={volume.get('distinct_employers')} outlook={outlook_label}"))
        return {
            "volume": volume,
            "compensation": compensation,
            "skill_stats": skills,
            "outlook": {"label": outlook_label, "reason": outlook_reason},
            "stage": "analysed",
        }

    return merge_analysis
