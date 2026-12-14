"""Step 2: the human-in-the-loop pause.

Deliberately two nodes. `clarify_questions` calls the model, `clarify_pause` only
interrupts - because on resume LangGraph re-runs the node from the top, and an
LLM call above the pause would be paid for twice.
"""
from __future__ import annotations

from typing import Any

from ..deps import Deps
from ..llm import LLMError
from ..models import AnswerRecord, ClarifyingQuestion, ClarifyingQuestions, ScoutState
from ..prompts import CLARIFY_SYSTEM

VAGUE_ANSWERS = {"", "idk", "i don't know", "dont know", "not sure", "any", "anything",
                 "whatever", "na", "n/a", "no idea", "doesn't matter", "as you like"}


def _fallback_questions(ambiguities: list[str], request: dict[str, Any]) -> list[ClarifyingQuestion]:
    role = request.get("role") or "this role"
    questions = []
    for index, topic in enumerate(ambiguities[:3], start=1):
        questions.append(ClarifyingQuestion(
            id=f"q{index}",
            question=f"Could you be more specific about {topic}?",
            why_it_matters=f"The search for {role} is too broad without it",
            example_answer="Software engineer, backend",
        ))
    if not questions:
        questions.append(ClarifyingQuestion(
            id="q1", question="Which role and location should I search?",
            why_it_matters="Both are needed before any search",
            example_answer="Data Analyst, Bengaluru",
        ))
    return questions


def make_clarify_questions_node(deps: Deps):
    def clarify_questions(state: ScoutState) -> dict[str, Any]:
        request = state.get("request", {})
        ambiguities = state.get("ambiguities", [])
        errors: list[str] = []
        try:
            result = deps.llm.structured(
                system=CLARIFY_SYSTEM,
                user=(f"Request: {request.get('role')} in {request.get('location')}.\n"
                      f"Ambiguities to resolve: {', '.join(ambiguities) or 'none listed'}"),
                schema=ClarifyingQuestions,
                context={"request": request, "ambiguities": ambiguities},
            )
            assert isinstance(result, ClarifyingQuestions)
            questions = result.questions
        except (LLMError, AssertionError, Exception) as exc:  # noqa: BLE001
            errors.append(f"clarify: model question writing failed, used the fallback set ({type(exc).__name__})")
            questions = _fallback_questions(ambiguities, request)
        return {"questions": [question.model_dump() for question in questions[:3]],
                "stage": "clarify", "errors": errors}

    return clarify_questions


def make_clarify_pause_node():
    def clarify_pause(state: ScoutState) -> dict[str, Any]:
        from langgraph.types import interrupt

        payload = {
            "stage": "clarify",
            "request": state.get("request", {}),
            "questions": state.get("questions", []),
            "round": state.get("clarification_rounds", 0) + 1,
        }
        resumed = interrupt(payload)
        answers = _normalise_answers(resumed, state.get("questions", []))
        return {
            "answers": answers,
            "clarification_rounds": state.get("clarification_rounds", 0) + 1,
            "stage": "clarify_answered",
        }

    return clarify_pause


def _normalise_answers(resumed: Any, questions: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Accept either {"answers": {id: text}} or {"answers": [{id, answer}]}."""
    raw = resumed.get("answers", resumed) if isinstance(resumed, dict) else resumed
    by_id = {question.get("id"): question.get("question", "") for question in questions}
    records: list[dict[str, str]] = []
    if isinstance(raw, dict):
        for key, value in raw.items():
            records.append({"question": by_id.get(key, key), "answer": str(value).strip()})
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                question_id = item.get("id") or item.get("question_id")
                text = item.get("answer") or item.get("value") or ""
                records.append({"question": by_id.get(question_id, item.get("question", question_id or "")),
                                "answer": str(text).strip()})
            else:
                records.append({"question": "", "answer": str(item).strip()})
    return records


def make_clarify_apply_node(deps: Deps):
    def clarify_apply(state: ScoutState) -> dict[str, Any]:
        request = dict(state.get("request", {}))
        answers = state.get("answers", [])
        remaining: list[str] = []
        notes: list[str] = []

        for record in answers:
            question = (record.get("question") or "").lower()
            answer = (record.get("answer") or "").strip()
            if answer.lower() in VAGUE_ANSWERS:
                remaining.append(f"the answer to \"{record.get('question')}\"")
                continue
            location_question = any(word in question for word in
                                    ("location", "city", "metro", "region", "which part of", "where in"))
            if location_question and "role" in question:
                # One question asking for both: "Data Analyst, Bengaluru".
                parts = [part.strip() for part in answer.split(",") if part.strip()]
                if parts:
                    request["role"] = parts[0]
                if len(parts) > 1:
                    request["location"] = parts[-1]
                notes.append(f"clarification: {record.get('question')} -> {answer}")
                continue
            if location_question:
                # The answer narrows the location even when the request already had
                # one: "Engineer, Texas" plus "Austin" must search Austin, not Texas.
                previous = request.get("location")
                request["location"] = answer
                if previous and previous.lower() not in answer.lower():
                    notes.append(f"clarification: {question} -> {answer} (narrowed from {previous})")
                continue
            if not request.get("role") and "role" in question:
                request["role"] = answer
                continue
            if "which kind of" in question:
                # "Software engineer, backend" answers the role question directly.
                request["role"] = answer.split(",")[0].strip()
                if "," in answer:
                    request["extra_details"] = ((request.get("extra_details") or "") +
                                                f" specialism: {answer.split(',', 1)[1].strip()}").strip()
                notes.append(f"clarification: {record.get('question')} -> {answer}")
                continue
            request["extra_details"] = ((request.get("extra_details") or "") +
                                        f" {record.get('question')} -> {answer}").strip()
            notes.append(f"clarification: {record.get('question')} -> {answer}")

        if request.get("role") and not request.get("location"):
            remaining.append("the location")

        return {
            "request": request,
            "ambiguities": remaining[:3],
            "stage": "clarify_applied",
            "errors": [],
        }

    return clarify_apply


def route_after_clarify(state: ScoutState) -> str:
    rounds = state.get("clarification_rounds", 0)
    if state.get("ambiguities") and rounds < 2:
        return "clarify_questions"
    return "plan_search"
