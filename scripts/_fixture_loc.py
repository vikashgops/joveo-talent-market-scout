import json
from app.config import Settings
from app.providers import FixtureProvider

s = Settings(llm_provider="stub", jobs_provider="fixture")
p = FixtureProvider(s)
for loc in ("Austin", "Texas", "Austin, Texas", ""):
    r = p.search(titles=["Software engineer", "Senior Software engineer"], location=loc,
                 country="us", days=30, limit=20)
    print(repr(loc), "->", len(r.postings), "postings;", (r.notes or [""])[0][:80])
data = json.loads(open("data/fixtures/us_engineer.json").read())
locs = {}
for row in data["postings"]:
    locs[row.get("location")] = locs.get(row.get("location"), 0) + 1
print("fixture locations:", list(locs.items())[:8])
