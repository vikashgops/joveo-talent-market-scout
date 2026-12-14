#!/bin/bash
set -e
cd /home/sandbox/work/joveo
. .venv/bin/activate
export GOOGLE_API_KEY=$(cat /home/sandbox/.vault/gemini-api-key-joveo-7c04e3/password)
export LLM_TIMEOUT=45
timeout 60 python scripts/run_cli.py --request "$1" --auto-approve-plan --out "$2" 2>/dev/null | tail -1
python3 - "$2" <<'PY'
import json, sys
b = json.load(open(sys.argv[1] + "/brief.json"))
c, v = b["compensation"], b["volume"]
print("analysed", v["postings_analysed"], "disclosed", c["postings_disclosed"],
      "share", round(c["share_disclosed"], 2), "median", c.get("median"),
      "skills", len(b["skills"]), "insights", len(b["insights"]), "outlook", b["hiring_outlook"])
PY
