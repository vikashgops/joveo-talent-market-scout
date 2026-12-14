import json
from app.config import Settings
from app.deps import Deps
from app.graph import build_graph
from langgraph.types import Command

s = Settings(llm_provider="stub", jobs_provider="fixture")
g = build_graph(Deps.build(s))
cfg = {"configurable": {"thread_id": "probe2"}}
snap = g.invoke({"request_text": "Engineer, Texas", "run_id": "probe2"}, cfg)
print("ambiguities:", snap.get("ambiguities"))
print("request:", snap.get("request"))
questions = snap.get("questions") or []
answers = {q.get("id"): "Software engineer, backend" for q in questions}
print("questions:", [q.get("id") for q in questions])
snap = g.invoke(Command(resume={"answers": answers}), cfg)
print("after clarify stage:", snap.get("stage"), "plan:", (snap.get("search_plan") or {}).get("title_variants"))
snap = g.invoke(Command(resume={"approved": True}), cfg)
print("postings:", len(snap.get("postings") or []), "fetch_stats:", json.dumps(snap.get("fetch_stats"))[:200])
brief = snap.get("brief") or {}
print("analysed:", (brief.get("volume") or {}).get("postings_analysed"),
      "skills:", len(brief.get("skills") or []))
