"""The brief cache, and what a client sees when a repeat search hits it.

The point of the cache is that a second identical search is instant, and the point of
these tests is that it never becomes a quiet lie: a hit is labelled as a hit, a
different plan or a different mode is a miss, and an expired entry is a miss.
"""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.cache import BriefCache
from app.main import CACHE, app


def _poll(client: TestClient, run_id: str, until: str, timeout: float = 60.0) -> dict:
    deadline = time.monotonic() + timeout
    body: dict = {}
    while time.monotonic() < deadline:
        body = client.get(f"/api/runs/{run_id}").json()
        if until == "pause" and body["pending"] and not body["busy"]:
            return body
        if until == "done" and body["finished"]:
            return body
        time.sleep(0.2)
    raise AssertionError(f"run never reached {until}: {body}")


def _finish_a_run(client: TestClient, text: str) -> dict:
    run_id = client.post("/api/runs", json={"request_text": text}).json()["run_id"]
    _poll(client, run_id, "pause")
    client.post(f"/api/runs/{run_id}/resume", json={"payload": {"approved": True}})
    return _poll(client, run_id, "done")


def test_a_put_entry_is_returned_until_it_expires():
    cache = BriefCache(ttl_seconds=600)
    cache.put("k", {"brief": {"summary": "x"}}, source_run_id="run-1", elapsed_seconds=9.4)
    hit = cache.get("k")
    assert hit is not None and hit.snapshot["brief"]["summary"] == "x"
    assert hit.source_run_id == "run-1" and hit.elapsed_seconds == 9.4

    short = BriefCache(ttl_seconds=1)
    short.put("k", {"brief": {}}, source_run_id="run-1", elapsed_seconds=1.0)
    time.sleep(1.1)
    assert short.get("k") is None


def test_the_cache_can_be_switched_off_and_stays_bounded():
    off = BriefCache(ttl_seconds=0)
    off.put("k", {"brief": {}}, source_run_id="run-1", elapsed_seconds=1.0)
    assert off.get("k") is None
    assert off.stats()["enabled"] is False

    small = BriefCache(ttl_seconds=600, max_entries=2)
    for i in range(4):
        small.put(f"k{i}", {"brief": {}}, source_run_id=f"run-{i}", elapsed_seconds=1.0)
    assert small.stats()["entries"] == 2


def test_an_identical_repeat_search_is_served_from_cache_and_says_so():
    CACHE.clear()
    with TestClient(app) as client:
        first = _finish_a_run(client, "Data Analyst, Bengaluru")
        assert first["brief"] and "cached" not in first

        run_id = client.post("/api/runs", json={"request_text": "Data Analyst, Bengaluru"}).json()["run_id"]
        _poll(client, run_id, "pause")
        second = client.post(f"/api/runs/{run_id}/resume",
                             json={"payload": {"approved": True}}).json()
        assert second["finished"] is True
        assert second["cached"]["hit"] is True
        assert second["cached"]["source_run_id"] == first["run_id"]
        assert second["brief"]["summary"] == first["brief"]["summary"]


def test_a_different_plan_or_request_is_not_served_the_cached_brief():
    CACHE.clear()
    with TestClient(app) as client:
        _finish_a_run(client, "Data Analyst, Bengaluru")

        # Same words, but the user edited the plan before approving it.
        run_id = client.post("/api/runs", json={"request_text": "Data Analyst, Bengaluru"}).json()["run_id"]
        paused = _poll(client, run_id, "pause")
        plan = dict(paused["search_plan"])
        plan["target_postings"] = 21
        client.post(f"/api/runs/{run_id}/resume",
                    json={"payload": {"approved": True, "plan": plan}})
        edited = _poll(client, run_id, "done")
        assert "cached" not in edited

        # A different request in the same deployment is its own key too.
        other = _finish_a_run(client, "Backend Engineer, Pune")
        assert "cached" not in other
