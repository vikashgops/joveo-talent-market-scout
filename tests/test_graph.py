"""The human-in-the-loop claim, proven rather than asserted.

The whole graph runs headless with a stub model and the fixture provider, so
these tests need no key and no network.
"""
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.graph import build_graph


def run(deps, thread="t"):
    graph = build_graph(deps, MemorySaver())
    config = {"configurable": {"thread_id": thread}}
    state = graph.invoke({"request_text": "Data Analyst, Bengaluru", "run_id": thread}, config)
    return graph, config, state


def test_clear_request_never_asks_a_question(deps):
    _, _, state = run(deps, "clear-1")
    pending = state.get("__interrupt__") or []
    assert pending and pending[0].value["stage"] == "plan"      # only the plan approval
    assert state.get("questions") in (None, [])


def test_ambiguous_request_pauses_then_resumes_on_the_same_thread(deps):
    graph = build_graph(deps, MemorySaver())
    config = {"configurable": {"thread_id": "amb-1"}}
    state = graph.invoke({"request_text": "Engineer, Texas", "run_id": "amb-1"}, config)
    pending = state["__interrupt__"][0].value
    assert pending["stage"] == "clarify"
    assert 1 <= len(pending["questions"]) <= 3

    state = graph.invoke(Command(resume={"answers": {"q1": "Software engineer, backend",
                                                     "q2": "Austin"}}), config)
    assert state["request"]["role"] == "Software engineer"
    # "which city or metro area in Texas" -> Austin must replace the state, not be
    # filed away as a detail, or the search keeps running against the whole state.
    assert state["request"]["location"] == "Austin"
    assert state["clarification_rounds"] == 1
    assert (state["__interrupt__"][0].value["stage"]) == "plan"


def test_plan_approval_resumes_into_a_finished_brief(deps):
    graph = build_graph(deps, MemorySaver())
    config = {"configurable": {"thread_id": "plan-1"}}
    graph.invoke({"request_text": "Data Analyst, Bengaluru", "run_id": "plan-1"}, config)
    state = graph.invoke(Command(resume={"approved": True}), config)
    assert state["stage"] == "done"
    assert state["brief"]["volume"]["postings_analysed"] > 0
    assert state["brief"]["insights"]
    assert state["brief_markdown"].startswith("# Talent market brief")


def test_resuming_a_finished_run_is_a_no_op(deps):
    graph = build_graph(deps, MemorySaver())
    config = {"configurable": {"thread_id": "noop-1"}}
    graph.invoke({"request_text": "Data Analyst, Bengaluru", "run_id": "noop-1"}, config)
    graph.invoke(Command(resume={"approved": True}), config)
    again = graph.invoke(Command(resume={"approved": True}), config)
    assert again["stage"] == "done"
    assert again["brief"]["volume"]["postings_analysed"] > 0


def test_edited_plan_is_honoured(deps):
    graph = build_graph(deps, MemorySaver())
    config = {"configurable": {"thread_id": "edit-1"}}
    state = graph.invoke({"request_text": "Data Analyst, Bengaluru", "run_id": "edit-1"}, config)
    plan = state["search_plan"]
    plan["title_variants"] = ["Business Analyst"]
    plan["target_postings"] = 25
    state = graph.invoke(Command(resume={"approved": True, "plan": plan}), config)
    assert state["brief"]["run_notes"]["plan_edited_by_user"] is True
    assert "Business Analyst" in state["brief"]["run_notes"]["plan"]["title_variants"]
