"""The status a client sees, over HTTP.

The bug this guards: a run is created, the response is built before the graph has written
any state, and `finished` was computed from an empty snapshot, so the very first poll said
"finished" with no brief. A client that trusts it stops polling and shows an empty page.
"""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.main import app


def _poll(client: TestClient, run_id: str, until: str, timeout: float = 60.0) -> dict:
    deadline = time.monotonic() + timeout
    body: dict = {}
    while time.monotonic() < deadline:
        body = client.get(f"/api/runs/{run_id}").json()
        # The graph writes the interrupt slightly before the driving task clears busy,
        # so a pause is only settled once both are true. That window is why `finished`
        # also requires "not busy".
        if until == "pause" and body["pending"] and not body["busy"]:
            return body
        if until == "done" and body["finished"]:
            return body
        time.sleep(0.2)
    raise AssertionError(f"run never reached {until}: {body}")


def test_a_run_that_was_just_created_is_busy_and_not_finished():
    with TestClient(app) as client:
        response = client.post("/api/runs", json={"request_text": "Data Analyst, Bengaluru"})
        assert response.status_code == 200
        body = response.json()
        assert body["busy"] is True
        assert body["finished"] is False
        assert body["brief"] is None


def test_a_paused_run_is_not_finished_and_carries_its_question_or_plan():
    with TestClient(app) as client:
        run_id = client.post("/api/runs", json={"request_text": "Engineer, Texas"}).json()["run_id"]
        paused = _poll(client, run_id, "pause")
        assert paused["finished"] is False
        assert paused["busy"] is False
        assert paused["questions"] or paused["search_plan"]
