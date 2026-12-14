# Talent Market Scout Agent

**Live: https://joveo-talent-scout-lovat.vercel.app** (a model key is configured, a jobs key is not:
the prose comes from `gemini-3.5-flash-lite` and the postings are the recorded dataset, and the page
says exactly that)

That build is deployed with the Vercel CLI from a copy of this tree rather than through Vercel's GitHub
integration, so the Vercel check on a commit here reads "Deployment was blocked". It is about the
integration, not the code. The `tests and evals` check is the one that runs the tests, and the URL
above is the deployment of record.

Turns a hiring request ("Data Analyst, Bengaluru") into an evidence-backed market brief: how many postings are open, what they pay, which skills employers ask for, and how hard the role will be to fill. Built as an explicit LangGraph graph with two human-in-the-loop pauses, a jobs API behind a LangChain tool, BM25 retrieval over the postings, and numbers that are computed rather than generated.

## In two minutes

**What it is.** A LangGraph agent with a human-in-the-loop pause before it fetches anything, a real tool call for postings, retrieval over what it fetched, and a brief whose every number is computed in Python and checked by a validator before the model's prose reaches the page. With a model key the prose comes from `gemini-3.5-flash-lite`; with no keys at all it runs on a deterministic stub over a recorded dataset. Either way the page and the brief say which one you are looking at, because a demo that quietly fakes a live model is worse than no demo.

**Where the numbers come from.** Each row is produced by the command beside it, on this machine, today.

| Check | Result | Reproduce |
| --- | --- | --- |
| Unit and integration tests | **98 passed** | `python -m pytest tests -q` |
| Behavioural evals (7 scenarios) | **7/7 cases, 26 assertions** | `python evals/run_evals.py` |
| Browser click-through, 390px and 1280px | **42 checks, 0 failures** | `python scripts/ui_smoke.py` |
| Retrieval quality | **4/4 assertions** (a term in one posting finds it) | part of the evals run |
| Live model run | **6-8 s cold, 0.7 s for a repeat** on `gemini-3.5-flash-lite`, about 6,100 tokens, $0 on the free tier | `python scripts/run_cli.py --request "Data Analyst, Bengaluru" --auto-approve-plan --out samples/01-data-analyst-bengaluru` |

**The documents.** `WRITE-UP.md` is the short technical write-up (decisions, tradeoffs, what I would change). `DEPLOY.md` is how the live URL is deployed and what its env vars are. `docs/performance.md` is the measurement table, with unrun rows marked.

## What it does

1. **Intake.** Reads the request into a typed state: role, location, seniority, work mode, currency.
2. **Clarify (pause 1).** If the request is ambiguous ("Engineer, Texas"), the graph pauses and asks one to three questions, then resumes on the same thread with the answers in state. A clear request skips the pause entirely.
3. **Plan.** Drafts a search plan: title variants, location, country, date range, target posting count.
4. **Plan approval (pause 2).** The plan is shown before anything is fetched and can be edited. Nothing is fetched without it.
5. **Fetch.** The model drives a `search_jobs` tool (capped at three rounds and a hard posting budget), then the postings are filtered for title relevance, sorted by recency, deduplicated, and capped.
6. **Enough postings?** If too few came back, the plan is broadened and the fetch repeats, at most twice. After that the run continues with what it has and says so in the brief.
7. **Analyse.** Postings are split into batches and fanned out in parallel with LangGraph's `Send` API. The model extracts skills and seniority per posting; everything numeric is computed in Python.
8. **Retrieve.** The postings are chunked and indexed with BM25 in pure Python, and the passages that match the request and its top skills are pulled out with scores. The retriever sits behind an interface, so an embeddings implementation drops in without touching the graph.
9. **Brief.** The model writes the summary, insights and recommendations against the computed statistics plus those retrieved passages, then a validator drops any claim the numbers cannot support.

## Architecture

```
START
  └─ intake ──(clear?)──────────────┐
       │ no                         │
       ▼                            │
  clarify_questions                 │
       ▼                            │
  clarify_pause  ◀── interrupt()    │
       ▼                            │
  clarify_apply ──(still vague?)────┤
       │ clear                      │
       ▼                            ▼
     plan_search ──▶ plan_pause ◀── interrupt()
                        ▼
                    plan_apply ──(rejected, once)──▶ plan_search
                        │ approved
                        ▼
                  fetch_postings ──(too few, max 2)──▶ broaden ──▶ fetch_postings
                        │ enough
                        ▼
                   analyse_batch (one Send per batch, parallel)
                        ▼
                  merge_analysis   (deterministic statistics)
                        ▼
                    write_brief    (BM25 top-k passages, then model prose over
                                    stats + passages, then the validator)
                        ▼
                       END
```

State (`app/models.py`, `ScoutState`) is a `TypedDict` of Pydantic models with reducers on the two keys parallel branches write (`batch_extractions`, `errors`).

| Field group | Fields | Why it exists |
| --- | --- | --- |
| Request | `request_text`, `request` | The typed hiring request every later node reads |
| Clarify | `ambiguities`, `questions`, `answers`, `clarification_rounds` | What was ambiguous, what was asked, what came back, and the round cap |
| Plan | `search_plan`, `plan_approved`, `plan_edited_by_user`, `plan_revisions` | The approved plan is the only thing the fetch reads |
| Fetch | `postings`, `fetch_stats`, `broaden_attempts` | Postings plus the audit trail of what was dropped and why |
| Analysis | `batch_extractions`, `volume`, `compensation`, `skill_stats`, `outlook` | Model extractions in, computed statistics out |
| Output | `brief`, `brief_markdown` | The deliverable in both formats |
| Diagnostics | `errors`, `stage` | Every fallback is recorded, and the UI can show where the run is |

## Operating it

- **Config is checked at startup.** A malformed value stops the app with the
  variable named (`BATCH_SIZE must be an integer, got 'lots'`), and asking for
  `JOBS_PROVIDER=adzuna` without keys fails immediately instead of at first use.
  `python scripts/check_config.py --ping` validates and proves the model in one call.
- **Logs are structured.** One JSON object per line on stderr (`app/logging.py`),
  with `run_id`, `node`, `model`, `latency_ms` and token counts, so a live failure
  is diagnosable from a host's log viewer. `LOG_FORMAT=text` for local reading.
- **A fallback is never silent.** If a live model call fails, the run continues on
  the deterministic path, the failure is named in the brief's run notes, and the
  brief renders a "Degraded run" banner. `/api/health` carries the model's failure
  count and last error.
- **CI** (`.github/workflows/ci.yml`) runs the tests, the evals and the config check
  on every push, with no keys and no network.
- **Access control for a shared link.** Set `DEMO_ACCESS_TOKEN` and the two endpoints that
  spend work require `X-Demo-Token` (or `?k=` on the page). `RATE_LIMIT_PER_MINUTE` caps
  each caller and `MAX_CONCURRENT_RUNS` caps work in flight, so a public URL cannot be used
  to burn someone's quota. Unset, the gate is off, which is what local development uses.
- **Persistence is a switch.** `RUN_STORE=sqlite` keeps a `runs` table (request, status,
  stage, postings, tokens, error) and `CHECKPOINT_BACKEND=sqlite` keeps the graph's
  checkpoints, so a paused run survives a restart on a disk that persists. Both default to
  memory. `/api/runs` lists what the deployment has handled.
- **The same search is an MCP tool.** `python scripts/mcp_server.py` speaks MCP over stdio
  and exposes `search_jobs`, so another agent or an IDE can call the same provider with the
  same caps as the graph's own tool. `pip install -r requirements-mcp.txt` first; it needs
  no model key.
- **Cost routing is one switch.** `COST_ROUTING=true` tries `LLM_CHEAP_MODEL` first and
  escalates to `LLM_MODEL` only when the cheap answer fails validation; each call logs the
  model that paid, the escalation count and the per-model split, so the cost delta is a
  number rather than a claim.
- **Retrieval is pluggable.** `RETRIEVER=bm25` (the default, no key), `embeddings` (needs a
  key), or `pgvector` (needs a Postgres DSN and a key). `app/retrieval_pg.py` holds the
  pgvector schema and SQL; it is unit-tested against a stub connection and has not been run
  against a live database. `RETRIEVAL_TOP_K` and `RETRIEVAL_CHUNK_CHARS` bound the retrieval.
- **The browser flows are checked, not assumed.** `scripts/ui_smoke.py` starts its own
  headless Chrome, clicks through both pauses and both run shapes at 390px and 1280px,
  and fails on a missing state, a horizontal scroll or any console error. It is how
  the four screenshots in `docs/screenshots/` are produced:
  `python scripts/ui_smoke.py --base-url http://127.0.0.1:8000 --screenshots docs/screenshots`.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # add your keys
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000.

**Keys**

- `GOOGLE_API_KEY` for Gemini. `app/llm.py` holds two implementations behind one interface, the Google client and a deterministic stub; a different provider is one more class there and nothing else changes.
- `ADZUNA_APP_ID` / `ADZUNA_APP_KEY` from https://developer.adzuna.com/signup (free, self-serve).

With no keys the app still runs: it falls back to a deterministic stub model and a recorded fixture dataset, and says so on screen and in the brief's run notes. That is deliberate, so the app can be reviewed without anyone's credentials.

## Running it without the browser

```bash
python scripts/run_cli.py --request "Data Analyst, Bengaluru" --auto-approve-plan --out samples/run-clear
python scripts/run_cli.py --request "Engineer, Texas" \
    --answers '{"q1": "Software engineer, backend", "q2": "Austin"}' \
    --auto-approve-plan --out samples/run-ambiguous
```

## Tests

```bash
python -m pytest tests -q
```

98 tests, no network and no API key needed:

- `test_normalize.py` salary shapes (annual, hourly, monthly, LPA, absent), currency detection, annualisation, predicted pay exclusion
- `test_skills.py` alias merging, counted once per posting, reporting floor
- `test_dedupe.py` fingerprint, legal suffixes, longest description wins, 60-day window
- `test_stats.py` percentiles, confidence thresholds, band publish floor, disclosure share, outlook rule
- `test_routing.py` both conditional edges, including the boundaries
- `test_graph.py` the pauses and resumes, headless: a clear request never asks a question, an ambiguous one pauses once and resumes on the same thread, an edited plan is honoured, resuming a finished run is a no-op
- `test_brief_validation.py` a model that claims 900 postings gets its claim dropped and flagged
- `test_retrieval.py` chunking, BM25 ranking, top-k with scores, and the pgvector branch asking for what it needs
- `test_retrieval_pg.py` the pgvector schema, the idempotent upsert and the cosine search, against a stub connection and a fake embedder
- `test_security.py` the token gate and the rate limiter: no token, wrong token, right token, the fourth call in a minute
- `test_store.py`, `test_persistence.py` the runs table and the SQLite checkpointer, including a pause that survives a restart
- `test_cost_routing.py` the cheap model answers, the cheap model fails validation and escalates, and the split is counted
- `test_mcp_tools.py` the MCP tool returns the same shape as the graph's own tool, with the same caps
- `test_config.py`, `test_live_path_contract.py` a bad setting stops startup by name, and the live path sends the model what it needs

## Evals

```bash
python evals/run_evals.py
```

Six scenarios run headless against fixtures, each asserting behaviour the brief names rather than just "it ran":

```
case                     result  assertions
------------------------------------------------------------------------------
clear request            pass    6/6 passed
ambiguous request        pass    4/4 passed
niche role               pass    3/3 passed
pay partially missing    pass    3/3 passed
more batches than one    pass    3/3 passed
provider failure         pass    3/3 passed
------------------------------------------------------------------------------
6/6 cases passed
```

What they prove: a clear request pauses only for plan approval, an ambiguous one pauses to clarify and resumes on the same thread, a niche role never invents a pay band, the disclosure share is a real share, postings are split into parallel batches above the batch size, and a dead provider produces a zero-posting brief with a warning instead of a crash.

## Metric definitions

Every number in the brief has a written rule behind it.

- **Volume.** Postings, never openings. Dedupe on normalised title, company and location inside a 60-day window; company legal suffixes stripped; 7/30-day recency and median age reported.
- **Compensation.** Disclosed pay only; predicted or estimated pay is excluded and counted separately. Hourly x2080, daily x260, weekly x52, monthly x12, LPA x100000, all converted to one annual figure in one currency before any statistic. Midpoint per posting for the distribution; median, p25 and p75 by linear interpolation; a band is published only at n of 5 or more, with n and the disclosure share always shown.
- **Skills.** Canonical name plus aliases (Postgres/PostgreSQL/psql), counted once per posting, shown at 3+ postings, variants listed so the merge is auditable.
- **Confidence.** Assigned in code: High at 15+ supporting postings and 50%+ of the pool, Medium at 5+, Low below that.
- **Outlook.** A written rule over posting volume, employer concentration and disclosure share, not a model's opinion.

## What I would do next

In the order I would actually do it.

1. **Run it against a live model and a live Adzuna key, and put the real latency and token numbers in `docs/performance.md`.** Everything in that table is marked unrun for exactly one reason: I did not have keys, and I was not willing to print a number I had not measured. This is a half-day, and it is the first thing.
2. **Replace the memory checkpointer with Postgres in the deployment.** The graph code does not change; the pause stops being tied to one serverless instance, which is the honest weak point of the live URL today.
3. **Embeddings retrieval live, measured on 200 postings.** The interface and the pgvector SQL are written and unit-tested; what is missing is a key and a database, and a row in the evals that compares BM25 against embeddings on the same queries.
4. **An MCP server with a second tool** (`get_posting`, so an agent can read one posting in full) and a small client example, because the point of the MCP surface is that another agent can use this without my UI.
5. **A `Store` for preferences** so currency and location carry across runs, which is the difference between a demo and something a recruiter uses twice.
6. **Ship it somewhere with a real database and a queue** (Fly.io or a small AWS ECS service with Postgres and Neon), so concurrency caps are real rather than per-instance.

## What is not built, and is not claimed

Named so a reviewer does not have to find out the hard way:

- **No AWS or GCP deployment.** It runs on Vercel. A container deploy with Postgres is item 6 above, not a thing this repo does.
- **No Snowflake, Looker or BI integration.** The brief mentions a data stack; nothing here writes to a warehouse or a dashboard. The brief's numbers are computed in Python and rendered as HTML and Markdown.
- **No OAuth or third-party account integrations.** The only auth is a shared demo token in front of the endpoints that spend work.
- **The live URL runs on the stub.** No model key and no jobs key are configured there, so a reviewer sees the deterministic path over fixtures, labelled as such. That is a deliberate choice so the link works for anyone.
- **pgvector is prepared, not live.** Schema, upsert and search are written and tested against a stub connection; no database has run them yet.

## Known limitations

- **The deployed demo runs on a free-tier model, so it is rate limited per minute.** Gemini's free
  tier answers 429 in bursts when several runs happen close together. The agent waits them out with
  two short backoffs (2 s, then 4 s) before it gives up on a call; if the model still refuses, the
  search tool is called directly so postings still arrive, and the prose falls back to the
  deterministic summary. Run notes then say plainly which parts were not model-written, and the
  brief carries a "Degraded run" banner. So a throttled minute costs you prose quality, not a
  broken page - and opening a recorded brief calls no model at all, which is the safe path to show
  if the key is throttled.
- **`MemorySaver` only.** A paused run is lost when the process restarts, and a second worker cannot see another worker's thread. Production would use `PostgresSaver`; the graph code does not change.
- **Adzuna descriptions are snippets.** Adzuna returns a truncated description with no detail endpoint, so skill extraction runs on partial text. A source with full descriptions (a company ATS API) would extract better skills.
- **Posted pay is not measured wages.** About 14% of US online postings disclose any pay, ranges average 28% of their midpoint, and posted wages run high in low-wage occupations and low in high-wage ones. The brief says so on every page.
- **One country per request.** Adzuna takes the country as a path segment, so a multi-country search would need one call per country.
- **No long-term memory.** A `Store` that remembers currency and location preferences across runs is the obvious next step and is not built.
- **The fixtures are labelled, and one of them is synthetic.** `data/fixtures/in_data_analyst.json` is hand-built so the app runs without a jobs key; `data/fixtures/us_engineer.json` is 60 real postings recorded from public company job boards on 12 Dec 2026, with the source noted inside the file. Both are labelled as fixtures in every brief they produce.
