"""LLM access.

Two implementations behind one small interface: the real Gemini client and a
deterministic stub used by tests and by offline runs. Nodes depend on the
interface, so a test never needs a key and never needs the network.
"""
from __future__ import annotations

import json
import re
from typing import Any, Protocol

from pydantic import BaseModel

from .config import Settings


class LLMError(RuntimeError):
    pass


class LLMClient(Protocol):
    def structured(self, *, system: str, user: str, schema: type[BaseModel],
                   context: dict[str, Any] | None = None) -> BaseModel: ...

    def tool_loop(self, *, system: str, user: str, tools: list[Any],
                  context: dict[str, Any] | None = None, max_rounds: int = 3) -> dict[str, Any]: ...


class GoogleLLM:
    """Gemini through langchain-google-genai, with one repair attempt."""

    def __init__(self, settings: Settings) -> None:
        from langchain_google_genai import ChatGoogleGenerativeAI

        if not settings.google_api_key:
            raise LLMError("GOOGLE_API_KEY is not set")
        self.settings = settings
        self.model = ChatGoogleGenerativeAI(
            model=settings.llm_model,
            google_api_key=settings.google_api_key,
            temperature=settings.llm_temperature,
        )

    def structured(self, *, system: str, user: str, schema: type[BaseModel],
                   context: dict[str, Any] | None = None) -> BaseModel:
        from langchain_core.messages import HumanMessage, SystemMessage

        runnable = self.model.with_structured_output(schema)
        messages = [SystemMessage(content=system), HumanMessage(content=user)]
        try:
            return runnable.invoke(messages)
        except Exception as first_error:  # malformed output, validation error, transport
            repair = (
                f"{user}\n\nYour previous answer failed validation with: {first_error}.\n"
                f"Return a valid object matching the schema. No prose, no markdown fences."
            )
            try:
                return runnable.invoke([SystemMessage(content=system), HumanMessage(content=repair)])
            except Exception as second_error:
                raise LLMError(f"{type(second_error).__name__}: {second_error}") from second_error

    def tool_loop(self, *, system: str, user: str, tools: list[Any],
                  context: dict[str, Any] | None = None, max_rounds: int = 3) -> dict[str, Any]:
        from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

        bound = self.model.bind_tools(tools)
        by_name = {tool.name: tool for tool in tools}
        messages: list[Any] = [SystemMessage(content=system), HumanMessage(content=user)]
        postings: list[dict[str, Any]] = []
        queries: list[str] = []
        errors: list[str] = []
        rounds = 0

        while rounds < max_rounds:
            rounds += 1
            try:
                reply = bound.invoke(messages)
            except Exception as exc:
                errors.append(f"model call failed: {type(exc).__name__}: {exc}")
                break
            messages.append(reply)
            tool_calls = getattr(reply, "tool_calls", None) or []
            if not tool_calls:
                break
            for call in tool_calls:
                tool = by_name.get(call.get("name"))
                if tool is None:
                    errors.append(f"model asked for unknown tool {call.get('name')}")
                    continue
                try:
                    result = tool.invoke(call.get("args") or {})
                except Exception as exc:
                    errors.append(f"tool {call.get('name')} failed: {type(exc).__name__}: {exc}")
                    messages.append(ToolMessage(content=f"error: {exc}", tool_call_id=call.get("id", "")))
                    continue
                postings.extend(result.get("postings", []))
                queries.extend(result.get("queries", []))
                errors.extend(result.get("errors", []))
                messages.append(ToolMessage(
                    content=json.dumps({"returned": result.get("count", 0),
                                        "notes": result.get("notes", [])[:3]}),
                    tool_call_id=call.get("id", ""),
                ))
        return {"postings": postings, "queries": queries, "errors": errors, "rounds": rounds}


class StubLLM:
    """Deterministic stand-in: same interface, no network, no key.

    It is deliberately not a mock of the model's judgement - it is a fixed
    implementation used to prove the graph's control flow and the deterministic
    statistics. Anything that depends on real judgement is marked in the tests.
    """

    def __init__(self) -> None:
        self.calls: list[str] = []

    # -- structured ------------------------------------------------------
    def structured(self, *, system: str, user: str, schema: type[BaseModel],
                   context: dict[str, Any] | None = None) -> BaseModel:
        from .models import (AnswerRecord, BriefDraft, ClarifyingQuestion, ClarifyingQuestions,
                             HiringRequest, Insight, RequestParse, SearchPlan)

        context = context or {}
        name = schema.__name__
        self.calls.append(name)

        if name == "RequestParse":
            text = context.get("request_text", "")
            role, location = _split_request(text)
            ambiguities = _stub_ambiguities(role, location)
            return RequestParse(
                request=HiringRequest(role=role, location=location),
                ambiguities=ambiguities,
                reasoning="stub parse",
            )

        if name == "ClarifyingQuestions":
            request = context.get("request", {})
            ambiguities = context.get("ambiguities", [])
            questions = []
            for index, topic in enumerate(ambiguities[:3], start=1):
                questions.append(ClarifyingQuestion(
                    id=f"q{index}",
                    question=f"Could you be more specific about {topic}?",
                    why_it_matters=f"Without it the search for {request.get('role', 'this role')} is too broad",
                    example_answer="Software engineer, backend",
                ))
            return ClarifyingQuestions(questions=questions or [ClarifyingQuestion(
                id="q1", question="Which role exactly?", why_it_matters="needed to search",
                example_answer="Data Analyst")])

        if name == "SearchPlan":
            request = context.get("request", {})
            role = request.get("role") or "Analyst"
            location = request.get("location") or "India"
            country = context.get("country_code", "in")
            return SearchPlan(
                title_variants=[role, f"{role} II", f"Senior {role}"],
                location=location,
                country_code=country,
                date_range_days=30,
                target_postings=60,
                rationale="stub plan",
            )

        if name == "BatchExtraction":
            from .analysis.skills import _ALIAS_INDEX  # reuse the same vocabulary
            from .models import BatchExtraction

            batch_id = context.get("batch_id", "batch")
            postings = context.get("postings", [])
            skills: dict[str, list[str]] = {}
            seniority: dict[str, str] = {}
            for posting in postings:
                text = (posting.get("description") or "").lower()
                found = []
                for alias, canonical in _ALIAS_INDEX.items():
                    if len(alias) < 3:
                        continue
                    if re.search(rf"\b{re.escape(alias)}\b", text):
                        found.append(canonical)
                skills[posting["id"]] = list(dict.fromkeys(found))[:12]
                seniority[posting["id"]] = (
                    "senior" if re.search(r"\b(senior|staff|principal|lead)\b", text) else "unspecified"
                )
            return BatchExtraction(batch_id=batch_id, skills=skills, seniority=seniority)

        if name == "BriefDraft":
            volume = context.get("volume", {})
            comp = context.get("compensation", {})
            skills = context.get("skills", [])
            outlook = context.get("outlook", {})
            analysed = volume.get("postings_analysed", 0)
            top_skill = skills[0] if skills else None
            insights = []
            if top_skill:
                insights.append(Insight(
                    claim=f"{top_skill['skill']} is the most requested skill, named in {top_skill['postings']} postings",
                    evidence_count=top_skill["postings"],
                    basis=f"skills.{top_skill['skill'].lower()}",
                ))
            if comp.get("median"):
                insights.append(Insight(
                    claim=f"Disclosed pay centres on {comp['currency']} {comp['median']:,} a year",
                    evidence_count=comp.get("postings_disclosed", 0),
                    basis="compensation.median",
                ))
            insights.append(Insight(
                claim=f"{volume.get('distinct_employers', 0)} employers are hiring for this role",
                evidence_count=analysed,
                basis="volume.distinct_employers",
            ))
            return BriefDraft(
                summary=(f"{analysed} postings for this role, from {volume.get('distinct_employers', 0)} employers. "
                         f"{comp.get('share_disclosed', 0):.0%} of them disclose pay."),
                insights=insights,
                recommended_title=context.get("role", "Analyst"),
                recommended_salary_band="from statistics",
                recommended_skills=[row["skill"] for row in skills[:5]] or ["Communication"],
                hiring_outlook=outlook.get("label", "Competitive"),
                outlook_reason=outlook.get("reason", "stub"),
            )

        raise LLMError(f"StubLLM has no canned output for {name}")

    # -- tools -----------------------------------------------------------
    def tool_loop(self, *, system: str, user: str, tools: list[Any],
                  context: dict[str, Any] | None = None, max_rounds: int = 3) -> dict[str, Any]:
        context = context or {}
        plan = context.get("plan", {})
        tool = tools[0]
        postings: list[dict[str, Any]] = []
        queries: list[str] = []
        errors: list[str] = []
        for title in (plan.get("title_variants") or [plan.get("role", "Analyst")])[:3]:
            try:
                result = tool.invoke({
                    "titles": [title],
                    "location": plan.get("location", ""),
                    "country": plan.get("country_code", "in"),
                    "days": plan.get("date_range_days", 30),
                    "limit": max(20, plan.get("target_postings", 60) // 2),
                })
            except Exception as exc:
                errors.append(f"tool failed: {type(exc).__name__}: {exc}")
                continue
            postings.extend(result.get("postings", []))
            queries.extend(result.get("queries", []))
            errors.extend(result.get("errors", []))
        return {"postings": postings, "queries": queries, "errors": errors, "rounds": 1}


def _split_request(text: str) -> tuple[str, str]:
    cleaned = (text or "").strip()
    parts = re.split(r"[,;]| in | at ", cleaned, maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(" ."), parts[1].strip(" .")
    return cleaned, ""


def _stub_ambiguities(role: str, location: str) -> list[str]:
    generic = {"engineer", "developer", "analyst", "manager", "consultant", "designer", "scientist"}
    ambiguities: list[str] = []
    if not location:
        ambiguities.append("the location")
    if role.strip().lower() in generic:
        ambiguities.append(f"which kind of {role.strip().lower()}")
    return ambiguities


def get_llm(settings: Settings) -> LLMClient:
    if settings.llm_provider == "stub":
        return StubLLM()
    return GoogleLLM(settings)
