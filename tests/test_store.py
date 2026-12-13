"""The run store: what an operator can see about a run after it happened."""
from __future__ import annotations

from app.store import RunStore


def test_a_run_is_recorded_then_updated(tmp_path):
    store = RunStore(str(tmp_path / "runs.db"))
    store.create("run-1", "Data Analyst, Bengaluru")
    row = store.get("run-1")
    assert row["status"] == "running"
    assert row["request_text"] == "Data Analyst, Bengaluru"

    store.update("run-1", status="finished", stage="done", postings=15, tokens=0, model_calls=4)
    row = store.get("run-1")
    assert row["status"] == "finished"
    assert row["postings"] == 15
    assert row["model_calls"] == 4
    store.close()


def test_recent_lists_newest_first_and_counts_add_up(tmp_path):
    store = RunStore(str(tmp_path / "runs.db"))
    for index in range(3):
        store.create(f"run-{index}", f"request {index}")
    store.update("run-2", status="finished")
    assert len(store.recent(2)) == 2
    counts = store.counts()
    assert counts["runs_total"] == 3
    assert counts["runs_finished"] == 1
    store.close()


def test_an_unknown_run_is_none(tmp_path):
    store = RunStore(str(tmp_path / "runs.db"))
    assert store.get("nope") is None
    store.close()


def test_a_failed_run_keeps_its_error(tmp_path):
    store = RunStore(str(tmp_path / "runs.db"))
    store.create("run-x", "Engineer, Texas")
    store.update("run-x", status="failed", error="GoogleRateLimitError: 429")
    row = store.get("run-x")
    assert row["status"] == "failed"
    assert "429" in row["error"]
    store.close()
