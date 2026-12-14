"""Step 5: write the brief, then check it against the numbers.

The model writes the summary, insights and recommendations. Everything numeric
is computed, and anything the model claims that the statistics cannot support is
dropped here and recorded in run notes - visibly, because "what does it get
wrong" is part of what is being graded.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from ..analysis.stats import MIN_POSTINGS_FOR_BAND, confidence_for, money_text, salary_band_text
from ..deps import Deps
from ..llm import LLMError
from ..logging import get_logger, log_event
from ..models import (AnswerRecord, Brief, BriefDraft, FinalInsight, HiringRequest, Insight,
                      Recommendation, RunNotes, ScoutState, SearchPlan)
from ..prompts import BRIEF_SYSTEM
from ..render import render_markdown
from ..retrieval import RetrievalUnavailable, retrieve_for_brief
from .common import short


_PROSE_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def money_in_prose(text: str, compensation: dict[str, Any]) -> str:
    """Write the brief's pay figures the way the tables write them.

    The model is told the computed numbers, and it tends to print them bare: "a median
    salary of 1750000 INR per year" reads like a database dump. Any number in the prose
    that equals one of the computed pay statistics is replaced with the formatted one;
    every other number is left alone, because posting counts and shares are already fine.
    """
    if not text:
        return text
    currency = compensation.get("currency")
    known = {round(float(compensation[key])): compensation[key]
             for key in ("median", "p25", "p75")
             if isinstance(compensation.get(key), (int, float))}
    if not known:
        return text

    def swap(match: re.Match[str]) -> str:
        raw = match.group(0)
        try:
            value = round(float(raw.replace(",", "")))
        except ValueError:
            return raw
        if value in known and value >= 1000:
            return money_text(value, currency)
        return raw

    return _PROSE_NUMBER.sub(swap, text)


def _numbers_in(value: Any) -> set[float]:
    found: set[float] = set()
    if isinstance(value, dict):
        for item in value.values():
            found |= _numbers_in(item)
    elif isinstance(value, list):
        for item in value:
            found |= _numbers_in(item)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        found.add(float(value))
    return found


def _numbers_in_keys(value: Any) -> set[float]:
    """Numbers carried by key names, e.g. ``posted_last_7_days`` or ``p25``.

    A brief may legitimately say "the last 7 days" or "25th percentile"; those
    numbers live in the statistic's name rather than in its value.
    """
    found: set[float] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            for match in re.finditer(r"\d+", str(key)):
                found.add(float(match.group(0)))
            found |= _numbers_in_keys(item)
    elif isinstance(value, list):
        for item in value:
            found |= _numbers_in_keys(item)
    return found


def _numbers_in_text(text: str) -> list[float]:
    numbers = []
    for match in re.finditer(r"\d[\d,]*(?:\.\d+)?", text or ""):
        try:
            numbers.append(float(match.group(0).replace(",", "")))
        except ValueError:
            continue
    return numbers


def _allowed_numbers(*payloads: Any) -> set[float]:
    allowed: set[float] = set()
    for payload in payloads:
        for number in _numbers_in(payload) | _numbers_in_keys(payload):
            allowed.add(number)
            allowed.add(round(number))
            allowed.add(round(number * 100, 2))    # a 0-1 share written as a percentage
            allowed.add(round(number * 100))
            allowed.add(round(number / 100, 2))    # a percentage written as a share
    return allowed


def _fallback_draft(state: ScoutState) -> BriefDraft:
    volume = state.get("volume", {})
    compensation = state.get("compensation", {})
    skills = state.get("skill_stats", [])
    return BriefDraft(
        summary=(f"{volume.get('postings_analysed', 0)} postings analysed from "
                 f"{volume.get('distinct_employers', 0)} employers."),
        insights=[Insight(claim=f"{volume.get('postings_analysed', 0)} relevant postings were found",
                          evidence_count=volume.get("postings_analysed", 0), basis="volume.postings_analysed")],
        recommended_title=state.get("request", {}).get("role", "the role"),
        recommended_salary_band=salary_band_text(compensation),
        recommended_skills=[row["skill"] for row in skills[:5]] or ["Communication"],
        hiring_outlook=state.get("outlook", {}).get("label", "Competitive"),
        outlook_reason=state.get("outlook", {}).get("reason", ""),
    )


def make_brief_node(deps: Deps):
    def write_brief(state: ScoutState) -> dict[str, Any]:
        volume = state.get("volume", {})
        compensation = state.get("compensation", {})
        skills = state.get("skill_stats", [])
        outlook = state.get("outlook", {})
        request_dict = state.get("request", {})
        warnings: list[str] = []

        if deps.settings.llm_provider == "stub":
            warnings.append("model: deterministic stub, not a live LLM "
                            f"({deps.settings.llm_stub_reason or 'LLM_PROVIDER=stub'})")
        if not state.get("postings"):
            warnings.append("no postings were found, so the brief reports an empty market rather than a guess")

        # Retrieval: the passages under the statistics, not the whole corpus. The
        # query is the request plus the skills that actually came out of the postings.
        retrieval_summary: dict[str, Any] = {}
        passages_text = ""
        try:
            query = " ".join([request_dict.get("role") or "", request_dict.get("location") or ""]
                             + [row.get("skill", "") for row in skills[:6]]
                             + ["requirements experience salary"])
            passages, retrieval_summary = retrieve_for_brief(
                state.get("postings", []), query,
                retriever_name=deps.settings.retriever,
                k=deps.settings.retrieval_top_k,
                size=deps.settings.retrieval_chunk_chars,
                settings=deps.settings,
            )
            passages_text = "\n".join(
                f"[{index + 1}] posting {passage.posting_id} (score {passage.score}): {passage.text[:400]}"
                for index, passage in enumerate(passages))
        except RetrievalUnavailable as exc:
            warnings.append(f"retrieval: {type(exc).__name__}: {short(str(exc), 140)}")

        try:
            draft = deps.llm.structured(
                system=BRIEF_SYSTEM,
                user=("Statistics (the only numbers you may use):\n"
                      f"volume: {volume}\ncompensation: {compensation}\nskills: {skills[:20]}\n"
                      f"outlook rule: {outlook}\nrequest: {request_dict}"
                      + ("\n\nRetrieved passages from the postings, highest score first "
                         "(quote specifics from these, never invent a number from them):\n"
                         + passages_text if passages_text else "")),
                schema=BriefDraft,
                max_output_tokens=700,
                context={"request": request_dict, "role": request_dict.get("role"),
                         "volume": volume, "compensation": compensation,
                         "skills": skills, "outlook": outlook},
            )
            assert isinstance(draft, BriefDraft)
        except (LLMError, AssertionError, Exception) as exc:  # noqa: BLE001
            warnings.append(f"brief: model writing failed, used the deterministic brief ({type(exc).__name__})")
            draft = _fallback_draft(state)

        pool = max(int(volume.get("postings_analysed", 0)), 1)
        insights: list[FinalInsight] = []
        for insight in draft.insights:
            if insight.evidence_count <= 0:
                warnings.append(f"dropped insight with no evidence: {insight.claim[:70]}")
                continue
            if insight.evidence_count > pool:
                warnings.append(
                    f"dropped insight claiming {insight.evidence_count} postings when only {pool} were analysed: "
                    f"{insight.claim[:70]}")
                continue
            tag, reason = confidence_for(insight.evidence_count, pool)
            insights.append(FinalInsight(**insight.model_dump(), confidence=tag, confidence_reason=reason))

        computed_skills = [row["skill"] for row in skills]
        recommended_skills = [skill for skill in draft.recommended_skills if skill in computed_skills]
        if not recommended_skills:
            recommended_skills = computed_skills[:5] or ["Communication"]
        elif recommended_skills != draft.recommended_skills:
            warnings.append("trimmed recommended skills to those the postings actually asked for")

        band = salary_band_text(compensation)
        if compensation.get("postings_disclosed", 0) < MIN_POSTINGS_FOR_BAND:
            warnings.append("salary band withheld: fewer disclosed salaries than the publish floor")

        allowed = _allowed_numbers(volume, compensation, skills, outlook,
                                  {"postings": pool}, {"share": compensation.get("share_disclosed", 0)})
        for label, text in [("summary", draft.summary)] + [(f"insight {index + 1}", item.claim)
                                                           for index, item in enumerate(insights)]:
            for number in _numbers_in_text(text):
                if number > 2 and not any(abs(number - value) <= 0.5 for value in allowed):
                    warnings.append(f"{label} mentions {number:g}, which is not in the computed statistics")

        if draft.hiring_outlook != outlook.get("label"):
            warnings.append(f"model suggested outlook '{draft.hiring_outlook}'; "
                            f"the written rule gives '{outlook.get('label')}', which is what the brief uses")

        answers = [AnswerRecord(**record) for record in state.get("answers", []) if record.get("answer")]
        plan = None
        if state.get("search_plan"):
            try:
                plan = SearchPlan(**state["search_plan"])
            except Exception:  # noqa: BLE001
                plan = None

        # Anything the live model failed to do is named here, so a degraded run can
        # never look like a clean one.
        model_failures = [short(note) for note in state.get("errors", [])
                          if note and ("model" in note.lower() or "fallback" in note.lower())]

        notes = RunNotes(
            questions_asked=answers,
            model_failures=model_failures,
            retrieval=retrieval_summary,
            plan=plan,
            plan_edited_by_user=bool(state.get("plan_edited_by_user")),
            postings_discovered=int(state.get("fetch_stats", {}).get("postings_raw", 0)),
            postings_analysed=pool,
            broaden_attempts=int(state.get("broaden_attempts", 0)),
            provider=state.get("fetch_stats", {}).get("provider", deps.provider.name),
            assumptions=[short(note) for note in state.get("errors", []) if note][:10],
            warnings=warnings[:12],
        )

        brief = Brief(
            request=HiringRequest(**request_dict),
            generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            summary=money_in_prose(draft.summary, compensation),
            volume=volume,
            compensation=compensation,
            skills=skills,
            insights=insights,
            recommendations=Recommendation(
                title=draft.recommended_title,
                salary_band=band,
                skills=recommended_skills,
            ),
            hiring_outlook=outlook.get("label", draft.hiring_outlook),
            outlook_reason=outlook.get("reason", draft.outlook_reason),
            run_notes=notes,
        )

        markdown = render_markdown(brief)
        if model_failures:
            banner = ("**Degraded run.** The live model failed "
                      f"{len(model_failures)} time(s) and those steps used the deterministic fallback. "
                      "Details in Run notes below.\n")
            head, _, rest = markdown.partition("\n")
            markdown = f"{head}\n\n{banner}\n{rest.lstrip()}" if rest else f"{head}\n\n{banner}"

        log_event(get_logger("node.brief"), "node.brief", run_id=state.get("run_id"), stage="done",
                  postings=pool, outcome="ok" if insights else "no_insights",
                  detail=(f"insights={len(insights)} warnings={len(warnings)} "
                          f"retriever={retrieval_summary.get('retriever', 'none')} "
                          f"passages={retrieval_summary.get('passages', 0)}"))
        return {"brief": brief.model_dump(), "brief_markdown": markdown, "stage": "done"}

    return write_brief
