import json
from app.config import Settings
from app.deps import Deps
from app.graph import build_graph
from langgraph.types import Command

s = Settings(llm_provider="stub", jobs_provider="fixture")
g = build_graph(Deps.build(s))
cfg = {"configurable": {"thread_id": "probe"}}
paused = g.invoke({"request_text": "Engineer, Texas", "run_id": "probe"}, cfg)
plan = paused.get("search_plan") or {}
print("plan:", plan.get("title_variants"), plan.get("location"), plan.get("target_postings"))
st = g.invoke(Command(resume={"approved": True}), cfg)
brief = st.get("brief") or {}
print("analysed:", (brief.get("volume") or {}).get("postings_analysed"))
print("skills:", [(x["skill"], x["postings"]) for x in (brief.get("skills") or [])][:8])
print("disclosed:", (brief.get("compensation") or {}).get("postings_disclosed"),
      "of", (brief.get("compensation") or {}).get("postings_total"))
