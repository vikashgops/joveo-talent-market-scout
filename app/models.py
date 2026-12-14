"""Pydantic models: the typed contract between every node.

The graph state is a TypedDict of these models (dicts at rest, so the
checkpointer can serialise it), and every LLM call returns one of the models
below through structured output - nothing is parsed out of free text.
"""
from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, Field

Confidence = Literal["High", "Medium", "Low"]
Outlook = Literal["Favourable", "Competitive", "Hard to fill"]


# --------------------------------------------------------------------------
# Step 1: intake
# --------------------------------------------------------------------------
class HiringRequest(BaseModel):
    role: str = Field(description="Job title or role as the user said it")
    location: str = Field(description="City, state or country the user named")
    seniority: str | None = Field(default=None, description="junior / mid / senior, if stated")
    work_mode: str | None = Field(default=None, description="remote / hybrid / on-site, if stated")
    currency: str | None = Field(default=None, description="ISO currency the user wants pay reported in")
    extra_details: str | None = Field(default=None, description="Anything else relevant in the request")


class RequestParse(BaseModel):
    """What the intake model returns."""
    request: HiringRequest
    ambiguities: list[str] = Field(
        default_factory=list,
        description="Genuinely search-blocking ambiguities, at most 3, phrased as short topics",
    )
    reasoning: str = Field(description="One sentence on why this is or is not clear enough to search")


# --------------------------------------------------------------------------
# Step 2: human in the loop
# --------------------------------------------------------------------------
class ClarifyingQuestion(BaseModel):
    id: str
    question: str
    why_it_matters: str
    example_answer: str


class ClarifyingQuestions(BaseModel):
    questions: list[ClarifyingQuestion] = Field(min_length=1, max_length=3)


class AnswerRecord(BaseModel):
    question: str
    answer: str


# --------------------------------------------------------------------------
# Step 3: plan and gather
# --------------------------------------------------------------------------
class SearchPlan(BaseModel):
    title_variants: list[str] = Field(min_length=1, max_length=8)
    location: str
    country_code: str = Field(description="Adzuna country code: in, us, gb, au, ca, de, fr, nl, sg ...")
    date_range_days: int = Field(ge=1, le=180)
    target_postings: int = Field(ge=5, le=240)
    rationale: str


class PlanApproval(BaseModel):
    approved: bool
    edited_plan: SearchPlan | None = None
    feedback: str | None = None


class Posting(BaseModel):
    id: str
    title: str
    company: str
    location: str
    description: str = ""
    url: str = ""
    source: str = ""
    created: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_period: str | None = None      # hour / day / month / year
    currency: str | None = None
    raw_salary: str | None = None


class FetchStats(BaseModel):
    queries_run: list[str] = Field(default_factory=list)
    postings_raw: int = 0
    duplicates_removed: int = 0
    irrelevant_removed: int = 0
    postings_kept: int = 0
    provider: str = ""
    provider_notes: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    broaden_attempts: int = 0


# --------------------------------------------------------------------------
# Step 4: analysis
# --------------------------------------------------------------------------
class BatchExtraction(BaseModel):
    """One batch of postings, extracted by the model."""
    batch_id: str
    skills: dict[str, list[str]] = Field(
        default_factory=dict,
        description="posting id -> raw skill names mentioned, as written in the posting",
    )
    seniority: dict[str, str] = Field(default_factory=dict, description="posting id -> junior/mid/senior/unspecified")
    notes: list[str] = Field(default_factory=list)


class SalaryStats(BaseModel):
    currency: str
    period: str = "year"
    postings_disclosed: int
    postings_total: int
    share_disclosed: float
    median: float | None = None
    p25: float | None = None
    p75: float | None = None
    minimum: float | None = None
    maximum: float | None = None
    converted_periods: dict[str, int] = Field(default_factory=dict)
    note: str | None = None


class SkillStat(BaseModel):
    skill: str
    postings: int
    share: float
    variants: list[str] = Field(default_factory=list)


class VolumeStats(BaseModel):
    postings_analysed: int
    postings_discovered: int
    posted_last_7_days: int
    posted_last_30_days: int
    median_age_days: float | None = None
    top_employers: list[dict[str, Any]] = Field(default_factory=list)  # [{company, postings}]
    distinct_employers: int = 0


# --------------------------------------------------------------------------
# Step 5: the brief
# --------------------------------------------------------------------------
class Insight(BaseModel):
    claim: str = Field(description="One specific, checkable finding")
    evidence_count: int = Field(ge=0, description="How many postings support it")
    basis: str = Field(description="Which computed statistic it rests on, e.g. 'skills.postgres.share'")


class BriefDraft(BaseModel):
    """What the model returns; confidence tags are assigned in code, not here."""
    summary: str
    insights: list[Insight] = Field(min_length=1, max_length=8)
    recommended_title: str
    recommended_salary_band: str
    recommended_skills: list[str] = Field(min_length=1, max_length=8)
    hiring_outlook: Outlook
    outlook_reason: str


class FinalInsight(Insight):
    confidence: Confidence
    confidence_reason: str


class RunNotes(BaseModel):
    questions_asked: list[AnswerRecord] = Field(default_factory=list)
    model_failures: list[str] = Field(
        default_factory=list,
        description="Live-model calls that failed and fell back; empty on a clean run",
    )
    retrieval: dict[str, Any] = Field(
        default_factory=dict,
        description="Which retriever ran, how many chunks it indexed, how many passages it returned",
    )
    plan: SearchPlan | None = None
    plan_edited_by_user: bool = False
    postings_discovered: int = 0
    postings_analysed: int = 0
    broaden_attempts: int = 0
    provider: str = ""
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class Recommendation(BaseModel):
    """What to advertise: a title, the computed band, and the skills to lead with."""
    title: str
    salary_band: str
    skills: list[str] = Field(default_factory=list, max_length=8)


class Brief(BaseModel):
    request: HiringRequest
    generated_at: str
    summary: str
    volume: VolumeStats
    compensation: SalaryStats
    skills: list[SkillStat]
    insights: list[FinalInsight]
    recommendations: Recommendation
    hiring_outlook: Outlook
    outlook_reason: str
    run_notes: RunNotes


# --------------------------------------------------------------------------
# Graph state
# --------------------------------------------------------------------------
class ScoutState(TypedDict, total=False):
    run_id: str
    request_text: str
    request: dict[str, Any]          # HiringRequest
    ambiguities: list[str]
    questions: list[dict[str, Any]]  # ClarifyingQuestion
    answers: list[dict[str, Any]]    # AnswerRecord
    clarification_rounds: int
    search_plan: dict[str, Any]      # SearchPlan
    cached_plan: dict[str, Any]      # a plan reused from an identical earlier search
    plan_hint: dict[str, Any]        # a plan read from the request by rule, no model call
    plan_approved: bool
    plan_edited_by_user: bool
    postings: list[dict[str, Any]]   # Posting
    fetch_stats: dict[str, Any]      # FetchStats
    broaden_attempts: int
    batch_extractions: Annotated[list[dict[str, Any]], operator.add]
    volume: dict[str, Any]
    compensation: dict[str, Any]
    skill_stats: list[dict[str, Any]]
    outlook: dict[str, Any]
    plan_revisions: int
    brief: dict[str, Any]
    brief_markdown: str
    stage: str
    errors: Annotated[list[str], operator.add]
