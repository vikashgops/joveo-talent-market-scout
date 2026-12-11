---
title: "Talent Market Scout Agent"
subtitle: "Design and build plan for the Joveo AI Enablement technical assessment"
---

<div class="meta">
Prepared 12 December 2026, 04:00 IST &nbsp;·&nbsp; Submission deadline 14 December 2026, 23:41 IST &nbsp;·&nbsp; Grading: graph architecture 25%, human-in-the-loop and robustness 20%, output quality 20%, prompting and structured output 15%, code and README 10%, extras 5%, write-up 5%. &nbsp;·&nbsp; Every external claim below was read live today and is listed under Sources; the data figures were measured on postings pulled today.
</div>

## The thesis

The brief says a working core with fewer extras scores better than many unfinished features. So the plan optimises for **a small graph where every number is computed and every routing decision is visible in the graph**, and makes each optional extra earn its place against that.

Three rules follow from the grading weights.

**The model writes prose and makes judgements; it never produces a number that reaches the brief.** Output quality is 20% and is defined as "every number traces back to real postings". An LLM asked for a median over 180 postings returns a plausible number that is wrong, and the interview is a live spot-check.

**Every pause, retry and fallback is a node or an edge you can point at on screen**, because the interview runs the agent on a role and location chosen on the spot and asks why it did what it did.

**Every metric has a written definition with a rule attached**, so a number in the brief can be defended under questioning instead of described.

## What the assessment is testing

- **25% graph architecture.** Rewards routing decided by the graph, not by a prompt. The brief's own diagram marks the two decisions, so both must exist as conditional edges whose routing is a pure function of state. The visible artifact is a Mermaid diagram in the README whose node names match the code, and a state explained field by field in the interview.
- **20% human-in-the-loop.** "The pause happens at the right moment, resumes correctly." Right moment means after intake and before spending API calls. Resumes correctly means the answers land in state on the same thread. The proof is a headless test that pauses and resumes, not a claim.
- **20% output quality.** "Every number traces back to real postings" is the strongest phrase in the brief: a reviewer takes a number and finds the postings behind it. Every insight therefore carries its n, and salary and skill figures are recomputable from the stored postings.
- **15% prompting and structured output.** Pydantic models rather than parsed text, and schema design counts: typed sub-models score better than one string field. "Reliable" implies a repair path when the model returns junk.
- **10% code and README.** One command to install, one to run, `.env.example`, and tests that pass without keys.
- **10% extras and write-up.** Extras count only when well integrated; the write-up explicitly values honesty about what the agent gets wrong.

The trap: the top three weights are structure and numbers. UI polish is worth at most 5%. Time spent on visuals before the graph, the pause and the validator are solid is time spent on the least-weighted part.

## What the data actually looks like

Measured today on 2,880 live postings pulled from eight company job boards (Greenhouse: stripe, figma, databricks, vercel; Ashby: openai, ramp, linear). This is the evidence behind the metric definitions further down.

- **Descriptions are long.** Median 6,702 characters, p10 4,800, p90 9,709, max 22,699. Two hundred full-text postings is roughly 350k tokens, so batching is not an optimisation, it is the only way the analysis step runs at all. Adzuna returns a snippet rather than the full posting, so its batches are smaller and cheaper and its skill extraction is correspondingly weaker. That goes in run notes.
- **Pay disclosure is a property of the source, not the market.** 79% of the Ashby postings and 77% of OpenAI's carried a pay summary, because those employers are covered by US pay-transparency rules. The national figure for online posts is 14%. The same metric therefore swings by a factor of five depending on the source, so disclosure share ships with its own n and the source name, always.
- **Pay arrives in shapes that break naive parsers:** "$207K – $285K • Offers Equity", "$174K – $245K", "$220,000 – $268,250", and behind the string sometimes a structured min/max/interval/currency, sometimes several tiers per posting. Adzuna instead gives annualised min/max plus a `salary_is_predicted` flag.
- **Ranges are wide.** One senior band ran $250K–$445K, 78% of its midpoint. A median alone hides that, so the brief shows a p25–p75 band and says what it is.
- **One posting is not one opening, and not one location.** A single posting listed 20 locations as a semicolon string. The brief counts postings and never says "openings".
- **Seniority is not in the title.** Across the pool: "engineer" 955, "manager" 665, "data" 127, "scientist" 54, "intern" 67, "junior" 0. A junior filter on titles returns nothing, so seniority is read from body text and defaults to unspecified.
- **Provider failures are routine.** Three of the twelve boards I tried returned 404. A dead provider is a normal state to handle, not an exception to crash on.

## Architecture decisions

### D1. An explicit graph, not an agent loop

**Decision:** one `StateGraph` with named nodes and two conditional edges (clarify or skip, enough postings or broaden).

**Rejected:** a ReAct agent that owns the loop. Less code, demos well, and hides exactly the two decisions the rubric asks to see. LangChain 1.x now ships `create_agent` on top of LangGraph, which makes this mistake easier to make and harder to spot.

**Cost:** more wiring, and a fixed shape. Mitigated by keeping the model inside the nodes that need judgement and out of the ones that need determinism.

### D2. State is a typed dictionary of Pydantic models

**Decision:** `ScoutState` is a `TypedDict` of Pydantic models, serialised to dicts at rest, with `Annotated[list, operator.add]` reducers on the two fields parallel branches write.

**Rejected:** one large Pydantic model (couples every node to every field) and an untyped dict (fails "explain it field by field" the moment a field goes missing).

**Why it matters:** the state is the contract and the thing the checkpointer persists. The reducers are not decoration: without them parallel batch results overwrite each other.

### D3. Numbers in Python, prose from the model

**Decision:** normalisation, percentiles, disclosure share, dedupe counts, skill counts and recency are computed in plain Python. The model returns a per-batch extraction and writes the summary and insights against a statistics object it is handed.

**Rejected:** the obvious build, which is to send the postings to the model and ask for the brief. It fails traceability on the first spot-check.

**Consequence:** a validator runs after the model writes. An insight whose evidence count exceeds the pool it describes is dropped and logged, and a number in the prose that is not in the computed statistics is flagged. Those guardrails ship visible, because "what does it get wrong" is graded.

### D4. Confidence tags from thresholds in code

**Decision:** High at 15 or more supporting postings and at least 50% agreement, Medium at 5 or more, Low below that. The model writes the claim; code assigns the tag.

**Rejected:** model self-assessment. Unfalsifiable, drifts between runs, and collapses when asked why one finding is High and another Medium.

**Cost:** 15 and 5 are a judgement call. They are explicit, applied identically, and cheap to retune.

### D5. Human-in-the-loop as two interrupts

**Decision:** `interrupt()` inside a `clarify` node, resumed with `Command(resume=answers)` on the same `thread_id` through a `MemorySaver`; a second pause for plan approval before any fetching.

**Rejected:** a pre-run form. Identical to a user, and it fails the actual requirement. The plan approval is on their "good to have" list and mirrors how their own product works (below), so it is the extra that earns its place.

### D6. One live jobs source, plus recorded fixtures

**Decision:** Adzuna as the only live source behind a small provider interface; recorded responses for tests and for any run without a key.

**Rejected, with reasons:** Remotive and Himalayas (their API pages ask that their jobs not be submitted to third-party sites, and an October test found Remotive returning the same 16 jobs for "marketing" and for "nurse"); Careerjet (key bound to approved server IPs); Jooble (a comma in the location returns nothing); The Muse (no keyword search); scraping LinkedIn or Naukri (the brief forbids it).

**Cost:** the app needs a key to do anything live. Two minutes of self-serve signup, and fixtures keep the tests honest without it.

**What Adzuna cannot do, stated up front:** description is a snippet with no detail endpoint, so skill extraction works on partial text; `salary_is_predicted=1` is an estimate and never counts as disclosed; country and page are path segments, so multi-country means multiple calls; the free tier is 25 calls a minute and 250 a day, which is why the fetch loop has a hard budget.

### D7. Model-driven tool calling, bounded

**Decision:** the jobs search is a `@tool` bound to the model, and the fetch node runs a capped tool loop (three rounds, hard posting budget) where the model picks queries from the plan.

**Rejected:** calling the search deterministically from the plan. Same output, less risk, but the brief requires that the model decides how to use the tool, and an interviewer will ask to see it.

### D8. FastAPI plus a small static page

**Decision:** FastAPI for start, resume and snapshot; one hand-written HTML/JS page, mobile-first.

**Rejected:** Streamlit (hides the state machine, cannot show a paused run cleanly) and Next.js (a second runtime and deploy for no visible gain).

### D9. `MemorySaver` now, a durable checkpointer later

**Decision:** `MemorySaver`, which the brief allows.

**Rejected:** Postgres or SQLite persistence. Right production answer, wrong three-day answer.

**Consequence:** a paused run dies with the process and a second worker cannot see the first worker's thread. That goes in the README and the write-up with the upgrade path named.

### D10. Prompts as versioned modules

**Decision:** every prompt lives in `app/prompts/` with a version string and a worked example, including a deliberately messy one.

**Rejected:** inline f-strings. Unversioned, unreviewable, and the role's must-haves name prompt engineering explicitly.

## Metric definitions

These are the definitions the brief will use, each with the rule attached, because this is where a live interviewer pushes hardest.

**Volume.** Count postings, never openings. Deduplicate on normalised title, company and location inside a 60-day window, the same shape Lightcast uses (it removes up to 80% of collected ads this way). Normalise company names before counting top employers, so "Acme Inc" and "Acme" are one employer. Report postings discovered, postings analysed, posted in the last 7 and 30 days, median age in days, distinct employers, and the top employers with their counts.

**Compensation.** Only disclosed pay enters the distribution. Predicted pay and model guesses never do. Convert hourly (x2080), daily (x260), weekly (x52), monthly (x12) and LPA to one annual figure in one currency before computing anything, and record the conversion per posting so it is auditable. Use each posting's range midpoint for the distribution and keep the range for width. Report median, p25 and p75 by linear interpolation, plus n and the disclosure share. Publish a band only at n of 5 or more, otherwise say "too few disclosed salaries to publish a band". State that this is posted pay, not measured wages.

**Skills.** Canonical name plus an alias list (Postgres/PostgreSQL, Node/Node.js, JS/JavaScript), counted once per posting, reported as "asked in X of Y postings (Z%)", and shown only at 3 or more postings, with the variants seen listed so the merge is auditable. This mirrors how the commercial taxonomies do it: one official name per skill, aliases recognised, context used to disambiguate, and a confidence floor before a match is shown.

**Hiring outlook.** An explicit rule over the computed numbers (posting volume, employer concentration, disclosure share, skill breadth), written down as thresholds. The honest framing: postings measure demand only, we cannot see talent supply, so the outlook is a demand-side read and says so in one line.

**The caveat that goes in the brief, not the appendix.** Only about 14% of US online posts carry any wage information, ranges average 28% of their midpoint, and posted wages run about 40% above measured wages in low-wage occupations and 20% below in high-wage ones. So a posting-derived median is a posted-wage median. One line in the brief, and the same line ready in the interview.

## LangGraph rules, from the installed source

Verified in langgraph 1.2.25 itself, not from memory. Each of these is a bug avoided.

1. **The interrupted node restarts from the top.** The `interrupt` docstring says it: "The graph resumes from the start of the node, re-executing all logic." Nothing with a side effect sits above a pause.
2. **One pause per node.** Multiple `interrupt()` calls in one node are matched positionally to resume values, which is a silent bug. Two pauses, two nodes.
3. **Resume payload is never `None`.** The scheduler's resume map treats `None` as "no resume", so the payload is always a non-empty dict, even when the user changed nothing.
4. **An interrupted run is a normal outcome.** The runner treats `GraphInterrupt` as "not a failure" and re-raises the collected interrupts, which surface as `__interrupt__` on the result. The API returns that payload; it does not catch an exception.
5. **`thread_id` is the cursor.** A plain dict input on an existing thread merges through reducers instead of resetting, so a fresh run gets a fresh `thread_id`, and resuming with nothing pending returns the saved result and runs nothing. A double-submit is therefore a no-op the UI must explain.
6. **`Send` workers get only their own payload**, not the full state, and parallel writes to a shared key need a reducer.
7. **`interrupt(payload, response_schema=Model)`** validates the resume value and ships a JSON Schema to the client, which is the clean way to render the question card. It needs `langgraph>=1.2.12`, so the floor is pinned.
8. **`MemorySaver` is `InMemorySaver`** and per process. Say it before they ask.

## Comparable work, and the company's own shape

- **A CrewAI job-market agent** (three agents, web search, markdown report): clean separation, finished artifact, but no typed state, no pause, no schema, a subjective 1-10 score, and no traceable number.
- **JobHarvestor** (scrapes LinkedIn, Naukri and Internshala; LLM skill extraction; K-Means tiers; LangGraph ReAct; Streamlit; public demo): real posting text and a shipped app, but scraping the brief forbids, a hidden graph, and no evidence counts.
- **Commercial bar:** a skill-intelligence page that publishes every figure with its n and disclosure share, and a weekly talent brief that attaches a source to every claim. That is the output standard: each insight carries its evidence count, in language a CSM can hand to a client.
- **Joveo's own product, Tandem:** "describe the role in one sentence, Tandem drafts the hiring plan, screens every applicant, runs the interviews, and books the calls, you make the final call", with the promises "you approve the plan before anything goes live" and "nothing sends without you" on its homepage. The brief's flow is Tandem's flow: intake, draft a plan, get approval, execute. The plan-approval pause is therefore not a rubric checkbox here, it is their product thesis, and the write-up says so in one sentence.

The gap every comparable leaves open is the same: structured, counted, traceable evidence with a human able to intervene mid-run. That is what this brief rewards, so that is where the effort goes.

## Phases

Work starts on his go-ahead. Times are IST.

| Phase | Window | Ships |
|---|---|---|
| 0. Research | done | Grading read, LangGraph verified at source, source review, live data measured, comparables |
| 1. Graph skeleton | 4h | Typed state, nodes, both interrupts, checkpointer, one real fetch, CLI run of a clear request |
| 2. Analysis and brief | 4h | Normalisation, dedupe, skill counting, batched parallel analysis, brief JSON and Markdown, the validator |
| 3. UI and samples | 3h | Phone-first UI with both pauses, two sample runs, **screenshots to him** |
| 4. Robustness and tests | 3.5h | Broaden loop, backoff, vague-answer handling, >200 batching, pytest suite, eval table |
| 5. Submission pack | 3h | README, one-page write-up PDF, walkthrough script, deployed link, **repo and demo for his go-ahead** |
| 6. Buffer | next morning | Fixes from his review, final samples, hand-off |

Roughly one working day, inside a three-day allowance, which leaves a day for the two things only he can do: the walkthrough video and the submission email, plus the separate AI interview due 14 December 23:30.

## Failure modes and handling

| Failure | Handling | Where |
|---|---|---|
| API 429, 5xx, timeout | Three attempts with exponential backoff, then the run continues on fixtures and says so | `providers._get_json` |
| Zero or few results | Broaden once by dropping seniority and widening titles, once more by widening location and date range, then continue and say so | `assess_sufficiency`, max 2 |
| More than 200 postings | Batches of 20 fanned out with `Send`, merged with reducers | `analyse` |
| Pay missing, hourly, monthly, "12 LPA" | Converted to one annual figure in one currency before any statistic, conversion recorded | `analysis/normalize.py` |
| Pay predicted, not disclosed | Excluded from the disclosure share and the distribution, counted separately | `providers` + `normalize` |
| Adzuna description is a snippet | Skill extraction runs on what is returned, limitation stated in the brief | `analyse` + run notes |
| Duplicates across queries | Title plus company fingerprint, then fuzzy title match within a company, 60-day window | `analysis/dedupe.py` |
| Vague answer to a question | One re-ask quoting the answer back, then proceed and record the assumption | `clarify` |
| Malformed structured output | Repair retry with the validation error, then a reduced schema, then continue with the deterministic half and a warning | `llm.structured` |
| Invented number or oversized evidence count | Validator drops the insight, logs it in run notes | `nodes/brief.py` |
| Context window overflow | Batching by construction, descriptions truncated | `analyse` |
| Double-submitted answer | Detected as a no-op resume and explained, not left hanging | API + UI |
| Process restart loses a paused run | Documented limitation, "this run expired, start again" | README |

## Testing strategy

The tests exist so the parts I can be wrong about are checkable without a model or a network, and the parts I cannot fully check are measured rather than claimed.

**Unit, no network:** salary parsing across the shapes the data actually shows, currency detection, annualisation factors, percentile maths against hand-computed cases, skill alias merging, dedupe across sources and across a 60-day window.

**Routing, no model:** table-driven cases for both conditional edges, including the boundaries: exactly the minimum postings, retries exhausted, a second ambiguity round.

**Graph integration, stub model:** the full graph headless, proving a clear request never pauses, an ambiguous one pauses exactly once, `Command(resume=...)` continues on the same thread, and plan approval resumes correctly. This is the test most take-homes do not have and the one that makes the human-in-the-loop claim checkable.

**Consistency:** a fabricated insight with an impossible evidence count is dropped, and a number absent from the statistics is flagged. This proves the guard runs.

**Eval harness:** six cases (clear, ambiguous, niche, missing pay, oversized result set, provider failure) against fixtures, printing a pass or fail table with the specific assertions, so the write-up can quote numbers instead of adjectives.

**What the tests do not prove:** that the prose is good, that the thresholds are right, or that Adzuna's location matching is sensible for every city. Those go in the write-up under known limitations.

## Definition of done

- [ ] Public repo, clean history, meaningful commits, no secrets, `.env.example`, assessment PDF not committed
- [ ] README with the graph diagram, setup, run, and known limitations
- [ ] Both pauses working from the UI, with a screenshot of each
- [ ] `samples/`: a clear request with no questions, an ambiguous one with questions and answers recorded, each with `brief.json` and `brief.md`
- [ ] Tests green, eval table captured
- [ ] Brief obeys the metric definitions: postings never openings, disclosed pay only, band only at n of 5 or more, the posted-pay caveat present, every insight carrying its n
- [ ] One-page write-up PDF
- [ ] Deployed link that opens cold in under a minute
- [ ] Walkthrough script plus an answer sheet for the live interview

## What he must be able to defend in the interview

1. **The graph, node by node:** why each node exists, what it reads and writes, which two edges are conditional.
2. **The state, field by field.** This is where "I generated it and never read it" shows in ten seconds.
3. **The pause:** where `interrupt()` fires, what the payload holds, how `Command(resume=...)` and `thread_id` bring it back, and why the node restarts on resume.
4. **Why the numbers are computed and not generated**, and what the validator drops when the model misbehaves.
5. **The metric definitions:** why postings and not openings, why disclosed pay only, why a band needs n of 5, and why 15 and 5 for confidence.
6. **The honest caveat:** posted wages are not wages, with the 14% and the 40%/20% bias ready.
7. **Three real limitations, offered unasked:** memory-only checkpointer, snippet-length descriptions, no long-term memory across runs.
8. **What he would build next, in order, and why that order.**

He should run it once and break it on purpose before the interview, because the recovery is more convincing than the happy path.

## Sources

Read live on 12 December 2026: the assessment PDF; careers.joveo.com role page; developer.adzuna.com overview and search docs; tandem.joveo.com and its candidate support pages; kb.lightcast.io 6957446 (job posting analytics methodology) and 7216059 (skills taxonomy v10); bls.gov/oes/oes_perc.htm (percentile wage definitions); nber.org/papers/w31984 (wage information in online posts); shouldapply.com/salary (percentile bands with a publish floor); job-badger.com/guides/job-board-apis (26 APIs tested, 3 October 2026); cleanjobdata.com Adzuna review (12 August 2026); docs.langchain.com pages for interrupts, Send and Command, checkpointers and the v1 migration; and the installed langgraph 1.2.25 source. Data figures come from 2,880 postings pulled today from eight public company job boards.
