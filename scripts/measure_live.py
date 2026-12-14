"""Measure a cold live run, then the same search again, against a local server."""
import json
import os
import subprocess
import sys
import time

import httpx

PORT = int(os.environ.get("PORT", "8123"))
BASE = f"http://127.0.0.1:{PORT}"


def wait_health(client, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            r = client.get(f"{BASE}/api/health")
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        time.sleep(0.5)
    raise SystemExit("server never came up")


def poll(client, run_id, until, timeout=180):
    deadline = time.monotonic() + timeout
    body = {}
    while time.monotonic() < deadline:
        body = client.get(f"{BASE}/api/runs/{run_id}").json()
        if until == "pause" and body["pending"] and not body["busy"]:
            return body
        if until == "done" and body["finished"]:
            return body
        time.sleep(0.25)
    raise SystemExit(f"run never reached {until}: {json.dumps(body)[:400]}")


def one_search(client, text):
    t0 = time.monotonic()
    run_id = client.post(f"{BASE}/api/runs", json={"request_text": text}).json()["run_id"]
    paused = poll(client, run_id, "pause")
    t_plan = time.monotonic() - t0
    t1 = time.monotonic()
    client.post(f"{BASE}/api/runs/{run_id}/resume", json={"payload": {"approved": True}})
    done = poll(client, run_id, "done")
    t_rest = time.monotonic() - t1
    return {
        "run_id": run_id,
        "plan_seconds": round(t_plan, 1),
        "brief_seconds": round(t_rest, 1),
        "total_seconds": round(time.monotonic() - t0, 1),
        "cached": done.get("cached"),
        "postings_found": done.get("postings_found"),
        "postings_analysed": (done.get("volume") or {}).get("postings_analysed"),
        "tokens": (done.get("brief") or {}).get("run_notes", {}).get("usage"),
        "target": (paused.get("search_plan") or {}).get("target_postings"),
    }


def main():
    env = dict(os.environ)
    server = subprocess.Popen(
        [".venv/bin/uvicorn", "app.main:app", "--port", str(PORT), "--log-level", "warning"],
        env=env, stdout=open("/tmp/measure-server.log", "wb"), stderr=subprocess.STDOUT,
    )
    try:
        with httpx.Client(timeout=30) as client:
            health = wait_health(client)
            print("provider", health["llm_provider"], "model", health["llm_model"],
                  "jobs", health["jobs"].get("name") or health["jobs"], flush=True)
            results = []
            results.append(("cold", one_search(client, "Data Analyst, Bengaluru")))
            print("cold", results[-1][1], flush=True)
            results.append(("repeat", one_search(client, "Data Analyst, Bengaluru")))
            print("repeat", results[-1][1], flush=True)
            health = client.get(f"{BASE}/api/health").json()
            print("cache", health["brief_cache"], flush=True)
            print("usage", health["llm_usage"], flush=True)
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()


if __name__ == "__main__":
    main()
