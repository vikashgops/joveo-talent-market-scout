"""Routing tests: the two decisions the brief asks to see, tested without a model."""
from app.models import HiringRequest
from app.nodes.clarify import route_after_clarify
from app.nodes.fetch import route_after_fetch
from app.nodes.intake import deterministic_ambiguities, route_after_intake
from app.nodes.plan import route_after_plan


def test_clear_request_skips_the_clarify_pause():
    request = HiringRequest(role="Data Analyst", location="Bengaluru")
    assert deterministic_ambiguities(request) == []
    assert route_after_intake({"ambiguities": []}) == "plan_search"


def test_generic_role_is_ambiguous():
    request = HiringRequest(role="Engineer", location="Bengaluru")
    assert any("which kind of engineer" in item for item in deterministic_ambiguities(request))
    assert route_after_intake({"ambiguities": ["which kind of engineer"]}) == "clarify_questions"


def test_state_level_location_is_ambiguous():
    request = HiringRequest(role="Software Engineer", location="Texas")
    assert any("Texas" in item for item in deterministic_ambiguities(request))


def test_missing_location_is_ambiguous():
    request = HiringRequest(role="Data Analyst", location="")
    assert any("location" in item for item in deterministic_ambiguities(request))


def test_second_clarification_round_is_capped():
    assert route_after_clarify({"ambiguities": ["still vague"], "clarification_rounds": 0}) == "clarify_questions"
    assert route_after_clarify({"ambiguities": ["still vague"], "clarification_rounds": 1}) == "clarify_questions"
    assert route_after_clarify({"ambiguities": ["still vague"], "clarification_rounds": 2}) == "plan_search"
    assert route_after_clarify({"ambiguities": [], "clarification_rounds": 1}) == "plan_search"


def test_fetch_routing_broadens_twice_then_analyses():
    assert route_after_fetch({"postings": [{}] * 3, "broaden_attempts": 0}) == "broaden"
    assert route_after_fetch({"postings": [{}] * 3, "broaden_attempts": 1}) == "broaden"
    assert route_after_fetch({"postings": [{}] * 3, "broaden_attempts": 2}) == "analyse"
    assert route_after_fetch({"postings": [{}] * 40, "broaden_attempts": 0}) == "analyse"


def test_plan_rejection_allows_one_revision():
    assert route_after_plan({"plan_approved": True}) == "fetch_postings"
    assert route_after_plan({"plan_approved": False, "plan_revisions": 0}) == "plan_search"
    assert route_after_plan({"plan_approved": False, "plan_revisions": 1}) == "fetch_postings"
