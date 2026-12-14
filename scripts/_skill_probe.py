import json, pathlib
from app.config import Settings
from app.deps import Deps
from app.graph import build_graph
from langgraph.types import Command

s = Settings(llm_provider="stub", jobs_provider="fixture")
data = json.loads(pathlib.Path("data/fixtures/us_engineer.json").read_text())
print("us fixture postings:", len(data["postings"]))
for target in (15, 25, 35, 45):
    g = build_graph(Deps.build(s))
    cfg = {"configurable": {"thread_id": f"t{target}"}}
    hint = {"title_variants": ["Engineer"], "location": "Texas", "country_code": "us",
            "date_range_days": 30, "target_postings": target, "rationale": "test"}
    g.invoke({"request_text": "Engineer, Texas", "run_id": f"t{target}", "plan_hint": hint}, cfg)
    st = g.invoke(Command(resume={"approved": True}), cfg)
    skills = st.get("skill_stats", [])
    print(target, "analysed", len(st.get("postings", [])), "skills", len(skills),
          [x["skill"] for x in skills[:4]])
