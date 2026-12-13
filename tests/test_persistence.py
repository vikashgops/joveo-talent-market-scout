"""Durability: a paused run survives a restart when the checkpointer is on disk.

This is the claim the write-up used to list as "what I would build next". It is now
a test: pause a run, throw the process's graph away, rebuild from the same SQLite
file, and resume it on the same thread.
"""
from __future__ import annotations

import sqlite3

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from app.graph import build_graph
from app.store import RunStore


def test_a_paused_run_survives_a_restart(tmp_path, deps):
    path = str(tmp_path / "checkpoints.db")
    thread = "durable-1"
    config = {"configurable": {"thread_id": thread}}

    first = sqlite3.connect(path, check_same_thread=False)
    graph = build_graph(deps, SqliteSaver(first))
    state = graph.invoke({"request_text": "Data Analyst, Bengaluru", "run_id": thread}, config)
    assert state["__interrupt__"][0].value["stage"] == "plan"
    first.close()                                   # the process "dies" here

    second = sqlite3.connect(path, check_same_thread=False)
    revived = build_graph(deps, SqliteSaver(second))
    paused = revived.get_state(config)
    assert paused.next, "the paused node must still be pending after the restart"
    assert paused.values["search_plan"], "the state written before the pause must still be there"

    finished = revived.invoke(Command(resume={"approved": True}), config)
    assert finished["stage"] == "done"
    assert finished["brief"]["volume"]["postings_analysed"] > 0
    second.close()


def test_the_run_store_survives_a_restart(tmp_path):
    path = str(tmp_path / "runs.db")
    store = RunStore(path)
    store.create("run-keep", "Data Analyst, Bengaluru")
    store.update("run-keep", status="finished", postings=15)
    store.close()

    reopened = RunStore(path)
    row = reopened.get("run-keep")
    assert row["status"] == "finished" and row["postings"] == 15
    reopened.close()
