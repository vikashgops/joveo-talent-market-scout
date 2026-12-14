"""Reproduce the smoke flow's brief and print what the skills section would render."""
import json
import sys
import time

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8204"
TEXT = sys.argv[2] if len(sys.argv) > 2 else "Engineer, Texas"


def poll(c, rid, until, timeout=120):
    end = time.monotonic() + timeout
    body = {}
    while time.monotonic() < end:
        body = c.get(f"{BASE}/api/runs/{rid}").json()
        if until == "pause" and body.get("pending") and not body["busy"]:
            return body
        if until == "done" and body["finished"]:
            return body
        time.sleep(0.25)
    raise SystemExit(f"stuck {until}")


with httpx.Client(timeout=60) as c:
    rid = c.post(f"{BASE}/api/runs", json={"request_text": TEXT}).json()["run_id"]
    paused = poll(c, rid, "pause")
    print("plan target:", (paused.get("search_plan") or {}).get("target_postings"),
          "variants:", (paused.get("search_plan") or {}).get("title_variants"))
    c.post(f"{BASE}/api/runs/{rid}/resume", json={"payload": {"approved": True}})
    done = poll(c, rid, "done")
    brief = done.get("brief") or {}
    skills = brief.get("skills") or []
    print("analysed:", (brief.get("volume") or {}).get("postings_analysed"))
    print("skills rows:", len(skills), [s["skill"] for s in skills[:6]])
    print("disclosed:", (brief.get("compensation") or {}).get("postings_disclosed"),
          "of", (brief.get("compensation") or {}).get("postings_total"))
    print("retrieval:", json.dumps((brief.get("run_notes") or {}).get("retrieval"))[:200])
