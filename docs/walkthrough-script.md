# Demo walkthrough script (2 to 3 minutes)

Record the screen, not the face, unless they ask otherwise. Speak slowly, and keep the code window open beside the app.

**0:00 to 0:20 — What it is**
"Talent Market Scout turns a hiring request into a market brief a CSM can hand to a client. It is a LangGraph graph, and the numbers in the brief are computed from the postings, not written by the model."

**0:20 to 0:50 — The clear path**
Type `Data Analyst, Bengaluru`, click Scout.
"The request was clear, so it skipped the clarifying pause. Here is the search plan it drafted: titles, location, date range, target count. Nothing is fetched until I approve it." Click Approve.
"Now it is fetching through a tool the model chose to call, then batching the postings and analysing them in parallel."

**0:50 to 1:20 — The brief**
Point at the KPIs, then the pay band, then the skills table.
"Fifteen postings, fifteen employers, 67% disclose pay, median 17.5 lakh. The band is p25 to p75 with the n beside it, and it is only published when at least five postings disclose pay. Each skill is counted once per posting, with aliases merged."
Open the insights.
"Every insight carries its confidence tag and the number of postings behind it. The tag is assigned in code from the evidence count, not by the model."

**1:20 to 1:50 — The ambiguous path**
Type `Engineer, Texas`, click Scout.
"This is the human-in-the-loop pause. The graph stopped mid-run and asked two questions, because 'engineer' could be software, civil or mechanical, and Texas is a state." Answer: `Software engineer, backend` and `Austin`. Submit.
"The answers came back into the same thread, the request was updated, and it continued from where it stopped."

**1:50 to 2:20 — The graph and the code**
Switch to the code, open `app/graph.py`.
"Twelve nodes, two conditional edges. This edge decides clarify or skip, this one decides enough postings or broaden. Both are pure functions of state, which is why I can test them without a model."
Open `tests/test_graph.py`.
"These tests run the whole graph headless: the pause, the resume on the same thread, and an edited plan being honoured."

**2:20 to 2:45 — Honest close**
Open the run notes drawer.
"Here is what the run warns about: anything the model claimed that the statistics could not support, and every fallback it took. Known limitations: the checkpointer is in memory, so a paused run dies with the process; Adzuna returns description snippets, so skill extraction works on partial text; and posted pay is not measured wages, which the brief says on every page."

## Questions they will ask, with the answer in one line

| Question | Answer |
| --- | --- |
| Why not one agent that decides everything? | Routing in the graph is visible and testable; in a prompt it is neither, and this brief grades exactly that. |
| Why compute the numbers instead of asking the model? | "Every number traces back to real postings" is 20% of the grade and a spot-check in the interview; a generated median does not survive either. |
| Where exactly does it pause? | Inside `clarify_pause` and `plan_pause`, via `interrupt()`, resumed with `Command(resume=...)` on the same `thread_id`. |
| What happens if the node above the pause already ran? | It runs again on resume, which is why no LLM call or fetch sits above an interrupt. |
| Why is the confidence tag in code? | So it is identical for every insight and can be defended: High at 15+ postings and half the pool, Medium at 5+. |
| What breaks first in production? | The in-memory checkpointer: a restart loses paused runs and a second worker cannot resume. Postgres is the fix and the graph does not change. |
| What does it get wrong? | Skill extraction on snippet-length descriptions, a judgement call in the thresholds, and thin briefs for niche roles in small cities. |
