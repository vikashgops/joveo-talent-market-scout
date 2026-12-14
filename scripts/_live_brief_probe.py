"""Walk the same path a visitor walks and print what the brief's skills section holds."""
import json
import os
import sys
import time

import httpx

BASE = os.environ.get("BASE", "https://joveo-talent-scout-lovat.vercel.app")
TOKEN = os.environ.get("TOKEN", "")
TEXT = sys.argv[1] if len(sys.argv) > 1 else "Engineer, Texas"
HEADERS = {"X-Demo-Token": TOKEN} if TOKEN else {}


def poll(c, rid, timeout=180):
    end = time.monotonic() + timeout
    body = {}
    while time.monotonic() < end:
        body = c.get(f"{BASE}/api/runs/{rid}", headers=HEADERS).json()
        if not body.get("busy") and (body.get("pending") or body.get("brief")):
            return body
        time.sleep(0.3)
    raise SystemExit(f"stuck: {json.dumps(body)[:200]}")


with httpx.Client(timeout=90) as c:
    rid = c.post(f"{BASE}/api/runs", json={"request_text": TEXT}, headers=HEADERS).json()["run_id"]
    for step in range(4):
        snap = poll(c, rid)
        pending = (snap.get("pending") or [{}])[0].get("value") or {}
        stage = pending.get("stage")
        print(f"step {step}: stage={snap.get('stage')} pending={stage}", flush=True)
        if snap.get("brief"):
            brief = snap["brief"]
            skills = brief.get("skills") or []
            print("analysed:", (brief.get("volume") or {}).get("postings_analysed"))
            print("skills rows:", len(skills), [s["skill"] for s in skills[:8]])
            print("disclosed:", (brief.get("compensation") or {}).get("postings_disclosed"),
                  "of", (brief.get("compensation") or {}).get("postings_total"))
            print("retrieval:", json.dumps((brief.get("run_notes") or {}).get("retrieval"))[:220])
            break
        if stage == "clarify":
            questions = pending.get("questions") or []
            answers = {}
            for q in questions:
                answers[q.get("id") or q.get("key") or "q1"] = "Software engineer, backend"
            c.post(f"{BASE}/api/runs/{rid}/resume", json={"payload": {"answers": answers}},
                   headers=HEADERS)
            continue
        if stage == "plan":
            c.post(f"{BASE}/api/runs/{rid}/resume", json={"payload": {"approved": True}},
                   headers=HEADERS)
            continue
        raise SystemExit(f"unknown stage {stage}")
