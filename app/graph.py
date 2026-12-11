"""The graph itself.

Two conditional edges, two pauses, one fan-out. The routing functions are pure
functions of state so they can be tested without a model, and the two pauses are
separate nodes from the work that precedes them (LangGraph re-runs a node from
the top when it resumes, so nothing expensive may sit above an interrupt).
"""
from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from .deps import Deps
from .models import ScoutState
from .nodes.analyse import make_analyse_batch_node, make_merge_node
from .nodes.brief import make_brief_node
from .nodes.clarify import (make_clarify_apply_node, make_clarify_pause_node,
                            make_clarify_questions_node, route_after_clarify)
from .nodes.fetch import make_fetch_node, route_after_fetch
from .nodes.intake import make_intake_node, route_after_intake
from .nodes.plan import (make_broaden_node, make_plan_apply_node, make_plan_node,
                         make_plan_pause_node, route_after_plan)
from .nodes.common import chunks


def build_graph(deps: Deps, checkpointer=None):
    builder = StateGraph(ScoutState)

    builder.add_node("intake", make_intake_node(deps))
    builder.add_node("clarify_questions", make_clarify_questions_node(deps))
    builder.add_node("clarify_pause", make_clarify_pause_node())
    builder.add_node("clarify_apply", make_clarify_apply_node(deps))
    builder.add_node("plan_search", make_plan_node(deps))
    builder.add_node("plan_pause", make_plan_pause_node())
    builder.add_node("plan_apply", make_plan_apply_node())
    builder.add_node("fetch_postings", make_fetch_node(deps))
    builder.add_node("broaden", make_broaden_node())
    builder.add_node("analyse_batch", make_analyse_batch_node(deps))
    builder.add_node("merge_analysis", make_merge_node(deps))
    builder.add_node("write_brief", make_brief_node(deps))

    builder.add_edge(START, "intake")
    builder.add_conditional_edges(
        "intake", route_after_intake,
        {"clarify_questions": "clarify_questions", "plan_search": "plan_search"},
    )
    builder.add_edge("clarify_questions", "clarify_pause")
    builder.add_edge("clarify_pause", "clarify_apply")
    builder.add_conditional_edges(
        "clarify_apply", route_after_clarify,
        {"clarify_questions": "clarify_questions", "plan_search": "plan_search"},
    )
    if deps.settings.require_plan_approval:
        builder.add_edge("plan_search", "plan_pause")
        builder.add_edge("plan_pause", "plan_apply")
    else:
        builder.add_edge("plan_search", "plan_apply")
    builder.add_conditional_edges(
        "plan_apply", route_after_plan,
        {"fetch_postings": "fetch_postings", "plan_search": "plan_search"},
    )
    builder.add_conditional_edges(
        "fetch_postings", _after_fetch(deps),
        {"broaden": "broaden", "analyse_batch": "analyse_batch"},
    )
    builder.add_edge("broaden", "fetch_postings")
    builder.add_edge("analyse_batch", "merge_analysis")
    builder.add_edge("merge_analysis", "write_brief")
    builder.add_edge("write_brief", END)

    return builder.compile(checkpointer=checkpointer or MemorySaver())


def _after_fetch(deps: Deps):
    """Either broaden and refetch, or fan out one analysis task per batch."""

    def route(state: ScoutState):
        decision = route_after_fetch(state)
        if decision == "broaden":
            return "broaden"
        postings = state.get("postings", [])
        batches = chunks(postings, deps.settings.batch_size)
        if not batches:
            return [Send("analyse_batch", {"batch_id": "batch-empty", "postings": [],
                                           "request": state.get("request", {})})]
        return [
            Send("analyse_batch", {"batch_id": f"batch-{index + 1}", "postings": batch,
                                   "request": state.get("request", {})})
            for index, batch in enumerate(batches)
        ]

    return route
