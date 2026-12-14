from app.analysis.dedupe import dedupe
from app.config import Settings
from app.nodes.common import filter_relevant, sort_recent
from app.providers import FixtureProvider

s = Settings(llm_provider="stub", jobs_provider="fixture")
p = FixtureProvider(s)
variants = ["Software engineer", "Software engineer II", "Senior Software engineer"]
for limit in (15, 20, 30):
    r = p.search(titles=variants, location="Austin", country="us", days=30, limit=limit)
    relevant, irrelevant = filter_relevant(r.postings, variants)
    kept, dups = dedupe(sort_recent(relevant))
    print(f"limit {limit}: raw={len(r.postings)} relevant={len(relevant)} irrelevant={irrelevant} kept={len(kept)}")
    print("   titles:", [x.title for x in r.postings[:6]])
