import json
import os
import sys
import time

import httpx

BASE = os.environ.get("BASE", "http://127.0.0.1:8205")
HEADERS = {}
TOKEN = os.environ.get("TOKEN", "")
if TOKEN:
    HEADERS["X-Demo-Token"] = TOKEN
ANSWERS = ["Software engineer, backend", "Austin"]


def poll(c, rid, timeout=180):
    end = time.monotonic() + timeout
    body = {}
    while time.monotonic() < end:
        body = c.get(f"{BASE}/api/runs/{rid}", headers=HEADERS).json()
        if not body.get("busy") and (body.get("pending") or body.get("brief")):
            return body
        time.sleep(0.3)
    raise SystemExit(f"stuck: {json.dumps(body)[:200]}")


with httpx.Client(timeout=120) as c:
    rid = c.post(f"{BASE}/api/runs", json={"request_text": "Engineer, Texas"},
                 headers=HEADERS).json()["run_id"]
    for step in range(4):
        snap = poll(c, rid)
        pending = (snap.get("pending") or [{}])[0].get("value") or {}
        stage = pending.get("stage")
        print(f"step {step}: stage={snap.get('stage')} pending={stage}", flush=True)
        if snap.get("brief"):
            brief = snap["brief"]
            print("analysed:", (brief.get("volume") or {}).get("postings_analysed"),
                  "discovered:", (brief.get("volume") or {}).get("postings_discovered"))
            print("skills:", len(brief.get("skills") or []),
                  [s["skill"] for s in (brief.get("skills") or [])[:6]])
            print("disclosed:", (brief.get("compensation") or {}).get("postings_disclosed"))
            print("plan:", json.dumps(snap.get("search_plan"))[:200])
            break
        if stage == "clarify":
            questions = pending.get("questions") or []
            answers = {}
            for index, q in enumerate(questions):
                answers[q.get("id") or f"q{index + 1}"] = ANSWERS[index] if index < len(ANSWERS) else "Austin"
            print("  answering:", answers, flush=True)
            c.post(f"{BASE}/api/runs/{rid}/resume", json={"payload": {"answers": answers}},
                   headers=HEADERS)
            continue
        if stage == "plan":
            print("  plan:", json.dumps(pending.get("plan"))[:200], flush=True)
            c.post(f"{BASE}/api/runs/{rid}/resume", json={"payload": {"approved": True}},
                   headers=HEADERS)
            continue
        raise SystemExit(f"unknown stage {stage}")
