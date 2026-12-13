"""Regression tests for the two bugs the first live run found.

Both were invisible to the stub-based tests: the stub reads the posting text from
``context``, so a live prompt that carried no postings still produced skills. These
tests assert what the *model* is actually sent, and that a failed model call cannot
leave a clean-looking brief behind.
"""
from __future__ import annotations

from typing import Any

from app.config import Settings
from app.deps import Deps
from app.llm import LLMError
from app.models import BatchExtraction
from app.nodes.analyse import DESCRIPTION_CHARS, make_analyse_batch_node
from app.nodes.brief import make_brief_node
from app.providers import FixtureProvider


class RecordingLLM:
    """Captures what a node asks the model for."""

    def __init__(self, response: Any) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def structured(self, *, system: str, user: str, schema: Any, context: Any = None) -> Any:
        self.calls.append({"system": system, "user": user, "schema": schema, "context": context})
        return self.response

    def tool_loop(self, **kwargs: Any) -> dict[str, Any]:  # pragma: no cover - not used here
        raise AssertionError("tool_loop is not part of this test")


class FailingLLM:
    """A live provider that refuses every call, as a rate limit or a 5xx would."""

    def structured(self, **kwargs: Any) -> Any:
        raise LLMError("GoogleRateLimitError: 429 RESOURCE_EXHAUSTED")

    def tool_loop(self, **kwargs: Any) -> dict[str, Any]:
        raise LLMError("GoogleRateLimitError: 429 RESOURCE_EXHAUSTED")


def _deps(llm: Any) -> Deps:
    settings = Settings.load()
    return Deps(settings=settings, llm=llm, provider=FixtureProvider(settings), search_tool=None)


def _batch_payload(description: str) -> dict[str, Any]:
    return {
        "batch_id": "batch-1",
        "postings": [{"id": "p1", "title": "Data Analyst", "company": "Swiggy",
                      "location": "Bengaluru, Karnataka", "description": description}],
        "request": {"role": "Data Analyst", "location": "Bengaluru"},
    }


def test_one_question_asking_for_role_and_location_sets_both():
    from app.nodes.clarify import make_clarify_apply_node

    class NoLLM:  # clarify_apply never calls the model
        def structured(self, **kwargs: Any) -> Any:  # pragma: no cover
            raise AssertionError("no model call expected")

        def tool_loop(self, **kwargs: Any) -> dict[str, Any]:  # pragma: no cover
            raise AssertionError("no model call expected")

    node = make_clarify_apply_node(_deps(NoLLM()))
    state = {
        "request": {"role": "", "location": ""},
        "answers": [{"question": "Which role and location should I search?",
                     "answer": "Data Analyst, Bengaluru"}],
    }

    out = node(state)

    assert out["request"]["role"] == "Data Analyst"
    assert out["request"]["location"] == "Bengaluru"
    assert out["ambiguities"] == []


def test_the_analysis_prompt_actually_carries_the_posting_text():
    description = "You will write SQL against our warehouse and build Power BI dashboards."
    llm = RecordingLLM(BatchExtraction(batch_id="batch-1", skills={"p1": ["SQL", "Power BI"]},
                                       seniority={"p1": "mid"}))
    node = make_analyse_batch_node(_deps(llm))

    result = node(_batch_payload(description))

    prompt = llm.calls[0]["user"]
    assert description in prompt, "the posting text must be in the prompt, not only in context"
    assert '"p1"' in prompt
    assert result["batch_extractions"][0]["skills"]["p1"] == ["SQL", "Power BI"]


def test_each_description_is_capped_before_it_reaches_the_model():
    llm = RecordingLLM(BatchExtraction(batch_id="batch-1", skills={}, seniority={}))
    node = make_analyse_batch_node(_deps(llm))

    node(_batch_payload("x" * (DESCRIPTION_CHARS * 3)))

    prompt = llm.calls[0]["user"]
    assert "x" * DESCRIPTION_CHARS in prompt
    assert "x" * (DESCRIPTION_CHARS + 1) not in prompt


def test_a_failed_model_call_is_named_in_the_brief_and_in_the_markdown():
    state: dict[str, Any] = {
        "run_id": "test-degraded",
        "request_text": "Data Analyst, Bengaluru",
        "request": {"role": "Data Analyst", "location": "Bengaluru"},
        "postings": [{"id": "p1"}],
        "volume": {"postings_analysed": 5, "postings_discovered": 5, "posted_last_7_days": 5,
                   "posted_last_30_days": 5, "median_age_days": 1.0, "top_employers": [],
                   "distinct_employers": 5},
        "compensation": {"currency": "INR", "period": "year", "postings_disclosed": 0,
                         "postings_total": 5, "share_disclosed": 0.0},
        "skill_stats": [{"skill": "SQL", "postings": 5, "share": 1.0, "variants": []}],
        "outlook": {"label": "Competitive", "reason": "enough postings"},
        "errors": ["model call failed: GoogleRateLimitError: 429 RESOURCE_EXHAUSTED"],
        "fetch_stats": {"postings_raw": 5, "provider": "fixture"},
        "answers": [],
        "search_plan": None,
    }

    result = make_brief_node(_deps(FailingLLM()))(state)

    failures = result["brief"]["run_notes"]["model_failures"]
    assert failures, "a failed live call must be recorded on the brief"
    assert "429" in failures[0]
    assert "Degraded run" in result["brief_markdown"]
    assert result["brief"]["run_notes"]["assumptions"], "the failure must also stay in the assumptions"


def test_a_clean_run_has_no_degraded_banner():
    llm = RecordingLLM(None)
    llm.response = _stub_like_draft()
    state: dict[str, Any] = {
        "run_id": "test-clean",
        "request_text": "Data Analyst, Bengaluru",
        "request": {"role": "Data Analyst", "location": "Bengaluru"},
        "postings": [{"id": "p1"}],
        "volume": {"postings_analysed": 5, "postings_discovered": 5, "posted_last_7_days": 5,
                   "posted_last_30_days": 5, "median_age_days": 1.0, "top_employers": [],
                   "distinct_employers": 5},
        "compensation": {"currency": "INR", "period": "year", "postings_disclosed": 0,
                         "postings_total": 5, "share_disclosed": 0.0},
        "skill_stats": [{"skill": "SQL", "postings": 5, "share": 1.0, "variants": []}],
        "outlook": {"label": "Competitive", "reason": "enough postings"},
        "errors": [],
        "fetch_stats": {"postings_raw": 5, "provider": "fixture"},
        "answers": [],
        "search_plan": None,
    }

    result = make_brief_node(_deps(llm))(state)

    assert result["brief"]["run_notes"]["model_failures"] == []
    assert "Degraded run" not in result["brief_markdown"]


def _stub_like_draft():
    from app.models import BriefDraft, Insight

    return BriefDraft(
        summary="5 postings from 5 employers.",
        insights=[Insight(claim="SQL appears in 5 postings", evidence_count=5, basis="skills.SQL")],
        recommended_title="Data Analyst",
        recommended_salary_band="not published",
        recommended_skills=["SQL"],
        hiring_outlook="Competitive",
        outlook_reason="enough postings",
    )
