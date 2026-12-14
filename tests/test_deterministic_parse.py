"""Reading a plain request without a model, and knowing when not to.

The speed change this guards: "Data Analyst, Bengaluru" is a role, a comma and a place,
and paying a model to rediscover that cost three to seven seconds before the approval
pause. The rules now read it, and they must hand the request back to the model the
moment it is genuinely unclear, because a wrong guess here is worse than a slow answer.
"""
from __future__ import annotations

from app.analysis.parse import hint_for, plan_for, read_request


def test_a_role_comma_place_is_read_without_a_model():
    request = read_request("Data Analyst, Bengaluru")
    assert request is not None
    assert request.role == "Data Analyst"
    assert request.location == "Bengaluru"


def test_the_place_can_be_introduced_with_in_or_at():
    for text, location in (("Backend Engineer in Pune", "Pune"),
                           ("Product Designer at London", "London")):
        request = read_request(text)
        assert request is not None, text
        assert request.location == location


def test_a_generic_role_is_left_to_the_model():
    assert read_request("Engineer, Bengaluru") is None
    assert read_request("Analyst, Pune") is None


def test_a_country_or_state_alone_is_left_to_the_model():
    assert read_request("Data Analyst, India") is None
    assert read_request("Engineer, Texas") is None


def test_a_question_or_a_bare_role_is_left_to_the_model():
    assert read_request("Should I hire a data analyst or a BI analyst?") is None
    assert read_request("Data Analyst") is None
    assert read_request("") is None


def test_the_plan_carries_the_place_country_and_a_small_target():
    request = read_request("Data Analyst, Bengaluru")
    plan = plan_for(request, default_country="in", target_postings=15)
    assert plan is not None
    assert plan.country_code == "in"
    assert plan.target_postings == 15
    assert plan.title_variants[0] == "Data Analyst"
    assert "Bengaluru" in plan.location


def test_hint_for_gives_both_halves_or_nothing():
    hint = hint_for("Data Analyst, Bengaluru")
    assert hint is not None
    request, plan = hint
    assert request["role"] == "Data Analyst" and plan["location"] == "Bengaluru"
    assert hint_for("Data Analyst") is None
