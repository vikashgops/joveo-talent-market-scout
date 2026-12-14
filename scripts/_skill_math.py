import json
import pathlib
from collections import Counter

from app.analysis.skills import canonicalise

def extract_skills(text):
    words = [w for w in (text or '').replace('/', ' / ').split()]
    found = set()
    for i in range(len(words)):
        for n in (1, 2, 3):
            candidate = ' '.join(words[i:i+n])
            name = canonicalise(candidate)
            if name:
                found.add(name)
    return found

for name in ("us_engineer", "in_data_analyst"):
    data = json.loads(pathlib.Path(f"data/fixtures/{name}.json").read_text())
    rows = data["postings"]
    print(name, "postings:", len(rows))
    for n in (15, 20, 42):
        sample = rows[:n]
        counter: Counter[str] = Counter()
        for row in sample:
            for skill in set(extract_skills(row.get("description") or "")):
                counter[skill] += 1
        above = [(s, c) for s, c in counter.most_common() if c >= 3]
        print(f"  first {n}: skills above floor 3 = {len(above)}", above[:6])
