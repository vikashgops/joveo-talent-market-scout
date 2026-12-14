# Handoff

Written 12 Dec 2026 for whoever picks this up next. Read this before touching anything.

Repo: https://github.com/vikashgops/joveo-talent-market-scout (branch `main`).

**Visibility: private, and it stays private.** His instruction on 13 Dec 2026, 02:23, was "abhi private krke build kro". It goes public only when he says so in those words; nothing in this repo should assume a public deploy, so a host has to be given access to the private repo (see `DEPLOY.md`). Joveo requires a public repo at submission, so the flip is one of the last steps and it is his to authorise.

**Keys: only his dedicated keys.** The probe runs on 13 Dec used a key borrowed from another project of his to prove the model path before his own keys existed. That key must not be used again, and no billing should be switched on for anything without his explicit go-ahead.
Assessment deadline: **14 Dec 2026, 23:41 IST**. The related AI interview (Joveo's Tandem product, recorded and transcribed) is due **14 Dec 23:30 IST**. He submits himself.

## What is done and proven

| Area | State | Proof |
| --- | --- | --- |
| Graph, state, routing | Done | `app/graph.py`, `app/models.py`; routing tests in `tests/test_routing.py` |
| Both human-in-the-loop pauses | Done and proven headless | `tests/test_graph.py` (pause, resume on the same thread, edited plan honoured, double resume is a no-op) |
| Batched parallel analysis | Done | `tests/` + eval case "more batches than one" |
| Deterministic statistics | Done | `tests/test_normalize.py`, `test_stats.py`, `test_skills.py`, `test_dedupe.py` |
| Brief validator | Done and proven | `tests/test_brief_validation.py` (a model claiming 900 postings gets dropped and flagged) |
| UI, phone and laptop | Done, screenshots captured | `docs/screenshots/`, taken from the running app |
| Tests | 52 passing, no network, no keys | `python -m pytest tests -q` |
| Evals | 6 cases, 22 assertions, all passing | `python evals/run_evals.py`, output in `docs/eval-output.txt` |
| README, write-up, walkthrough script | Done | `README.md`, `WRITE-UP.md`, `docs/write-up.pdf`, `docs/walkthrough-script.md` |
| Live model path (Gemini) | **Proven on the fixture dataset**, 13 Dec | `docs/performance.md`; run logs in `samples/*/run-meta.json` |
| Structured logging | Done | `app/logging.py`; one JSON line per node, model call and provider call |
| Startup config validation | Done | `app/config.py` (`ConfigError`), `scripts/check_config.py`, `tests/test_config.py` |
| CI | Done | `.github/workflows/ci.yml` runs tests, evals and the config check on every push |
| Regression tests for the two live bugs | Done | `tests/test_live_path_contract.py`: the analysis prompt must carry the posting text, and a failed model call must appear in `run_notes.model_failures` and in the brief's banner |
| Render blueprint | Done, untested against Render | `render.yaml`, secrets marked `sync: false` so they are asked for at deploy time |
| Browser smoke test | Done | `scripts/ui_smoke.py`: headless Chrome, both widths, both pauses, 42 checks, fails on console errors |
| No-key demo note in the UI | Done | A "This is the no-key demo" card that says exactly what is fixed and what is real |
| Access control | Done | `app/security.py`: shared token (`DEMO_ACCESS_TOKEN`), per-IP sliding window, concurrency ceiling; `tests/test_security.py` |
| Run store + durable checkpoints | Done | `app/store.py` (SQLite `runs` table), `CHECKPOINT_BACKEND=sqlite`; `tests/test_store.py`, `tests/test_persistence.py` |
| pgvector retriever | Prepared, not live | `app/retrieval_pg.py`: schema with an HNSW cosine index, idempotent upsert, cosine search; unit-tested against a stub connection. Needs `PGVECTOR_DSN` and an embeddings key |
| MCP server | Done, verified over stdio | `scripts/mcp_server.py` exposes `search_jobs` through `app/mcp_tools.py`; an initialize + tools/list + tools/call probe returns real postings |
| Cost routing | Done, keyless to test | `ModelRouter` in `app/llm.py`: cheap model first, escalate on a validation failure, escalation count and per-model split in the log and `/api/health`; `tests/test_cost_routing.py` |
| Retrieval (BM25) | Done, keyless | `app/retrieval.py`: chunking, BM25, scored passages into the brief prompt, pluggable `Retriever` interface; `tests/test_retrieval.py` and the retrieval-quality eval |

## What is NOT proven, in order of risk

1. **The live jobs path has never run.** `AdzunaProvider` is written against their documented API but has never been called with a real key. Check pagination, `salary_is_predicted` handling, and the `where` parameter on a real response.
2. **Nothing is deployed.** No public URL exists yet.
3. **The two samples are fixture runs.** `samples/run-clear` and `samples/run-ambiguous` were produced on the synthetic India fixture. The live model now works (see below), but the samples were not re-made with it, and no run has used live Adzuna postings. Re-make both once the keys are in.

### Two UI bugs the click-through found (both fixed on 13 Dec, late)

- **A resume re-rendered the pause it had just left.** The resume endpoint returned a
  snapshot taken before the graph had consumed the resume, so the client saw the old
  interrupt, stopped polling and redrew the same card. Answering the clarify questions
  looked like it did nothing. Fixed with a `busy` flag on the run: a pause or a brief
  only counts once the graph has settled.
- **A failed sample load left a blank page.** `openSample` had no error path, so a bad
  name produced an unhandled rejection and nothing on screen. It now shows the failure
  and a way back.

### Two bugs the first live run found (both fixed on 13 Dec)

- **The default model was retired.** `LLM_MODEL=gemini-2.5-flash` returns 404 "no longer available to new users" for a new API key. Every node fell back to the stub, so a "live" run would have produced stub prose with live badges. Default is now `gemini-3.5-flash`. `gemini-flash-latest` was also tried and did not answer within 30-50s in two probes, so it is not used.
- **The analysis prompt never contained the postings.** `analyse_batch` passed the posting text in `context`, which only the stub reads; the live model was asked to "extract skills for 20 postings" with no postings in the prompt, and returned nothing. Skills were empty and the brief said "no skill met the reporting floor". Fixed by serialising the postings into the user message (`app/nodes/analyse.py`). After the fix: skills extracted for 17 of 17 postings, 4 insights, 0 validator warnings.

## Live model path: what was actually run and measured (13 Dec)

Fixture job data, live Gemini `gemini-3.5-flash`, `python scripts/run_cli.py --auto-approve-plan`:

| Run | Postings | Wall time | Model calls | Tokens |
| --- | --- | --- | --- | --- |
| before the analysis fix | 20 | 29.2 s | 7 | 7,981 |
| after the analysis fix | 17 | 35.5 s | 5 | 10,540 |

Per-call latency on the same model: intake 2.2-5.0 s, plan 2.5-3.0 s, one 17-posting batch 17.3 s, brief 7.9 s, tool loop 4.2-5.9 s for two rounds. Full table and the per-posting token split are in `docs/performance.md`.

**Free-tier quota is the thing to watch.** The key used for these probes was a free-tier key, and it hit `RESOURCE_EXHAUSTED`: 20 generate-content requests per day per model. One full run costs 5-7 requests, so a free key allows about three runs a day. For a link a reviewer will open, the key must be in a project with billing enabled (the per-token cost of a run at these numbers is a fraction of a cent). The app degrades honestly when the quota runs out: the run continues with what it has and the 429 lands in the run notes, which is what happened in the run above.

## Config switches

All in `.env` (see `.env.example`). Nothing in the graph changes between modes.

| Variable | Values | Effect |
| --- | --- | --- |
| `LLM_PROVIDER` | `google` \| `stub` | `google` uses Gemini via `langchain-google-genai`. With no key the app falls back to `stub` and says so on screen and in run notes |
| `GOOGLE_API_KEY` | key | Required for the live model |
| `LLM_MODEL` | `gemini-3.5-flash` (default) | Model name. `gemini-2.5-flash` is retired for new keys |
| `LLM_TIMEOUT` / `LLM_MAX_RETRIES` | 60 / 2 | Per-request timeout and transport retries before a node falls back |
| `RETRIEVER` | `bm25` \| `embeddings` | Which retriever feeds the brief. `embeddings` needs a key and is not implemented |
| `DEMO_ACCESS_TOKEN` | any string | Turns on the access gate for the two endpoints that spend work |
| `RATE_LIMIT_PER_MINUTE` / `MAX_CONCURRENT_RUNS` | 20 / 3 | Per-IP window and ceiling on runs in flight |
| `RUN_STORE` / `CHECKPOINT_BACKEND` | `memory` \| `sqlite` | Where the runs table and the checkpoints live |
| `JOBS_PROVIDER` | `auto` \| `adzuna` \| `remotive` \| `fixture` | `auto` = Adzuna when keys exist, else the fixture dataset |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | from https://developer.adzuna.com/signup | Free, self-serve, instant |
| `BATCH_SIZE` | default 20 | Postings per analysis batch |
| `MIN_POSTINGS_FOR_ANALYSIS` | default 12 | Below this the fetch broadens |
| `REQUIRE_PLAN_APPROVAL` | default `true` | The second pause |

## The live re-run, in order

```bash
cd joveo-talent-market-scout
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # fill in GOOGLE_API_KEY, ADZUNA_APP_ID, ADZUNA_APP_KEY

# 0. Prove the keys and the model name before spending a run on them
python scripts/check_config.py --ping

# 1. Smoke-test the live path on one request before anything else
python scripts/run_cli.py --request "Data Analyst, Bengaluru" --auto-approve-plan --out /tmp/live-smoke
```

Read `/tmp/live-smoke/brief.md`. What to check: the summary is prose, not the stub's template; every insight cites a real posting count; the salary band matches `brief.json.compensation`. If a node fell back, `run_notes.assumptions` and `run_notes.warnings` say which one and why. Fix the schema or prompt, re-run.

```bash
# 2. Re-make both samples on live data (overwrite the fixture ones)
python scripts/run_cli.py --request "Data Analyst, Bengaluru" --auto-approve-plan --out samples/run-clear
python scripts/run_cli.py --request "Engineer, Texas" \
    --answers '{"q1": "Software engineer, backend", "q2": "Austin"}' \
    --auto-approve-plan --out samples/run-ambiguous

# 3. Re-run the tests and the evals (they use the stub, so they must still pass)
python -m pytest tests -q && python evals/run_evals.py
```

## Re-taking the screenshots

Start the app, then drive headless Chrome at the two widths. This is exactly how the current four were made:

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 &

shot() { google-chrome --headless --disable-gpu --no-sandbox --hide-scrollbars \
  --window-size=$2 --virtual-time-budget=20000 --screenshot=$3 "$1"; }

shot "http://127.0.0.1:8000/?sample=run-clear" "390,1750" docs/screenshots/phone-brief.png
shot "http://127.0.0.1:8000/?sample=run-clear" "1280,1000" docs/screenshots/laptop-brief.png
shot "http://127.0.0.1:8000/?request=Engineer%2C%20Texas&auto=1" "390,900" docs/screenshots/phone-clarify.png
shot "http://127.0.0.1:8000/?request=Data%20Analyst%2C%20Bengaluru&auto=1" "1280,900" docs/screenshots/laptop-plan.png
```

Look at the PNGs before committing them. The header badges must no longer say "offline fixture data" or "stub model, no API key" once the keys are in, and if they still do, the keys are not being read.

## Deploy

Full checklist in `DEPLOY.md`. Short version: Render free tier is the best fit (a long-running Python process, which is what a checkpointed graph needs). Vercel is the wrong host here: serverless instances each get their own `MemorySaver`, so a paused run would not be resumable, and the free tier times out long before a batched analysis finishes.

## Preflight result before any visibility change

Scanned on 12 Dec 2026: the working tree and the full git history.

- No API keys, tokens, private keys, `x-access-token` strings or vault paths anywhere in the tree or in history.
- No `.env` committed; only `.env.example` with empty values.
- The assessment PDF is **not** in the repo (Joveo's rules forbid committing it).
- No personal identifiers (phone number, personal email, address) in code, docs or fixtures.
- Commit author is `Vikash Gopalak <vikashgopalak@gmail.com>`. Public repos expose the commit email. If he wants to avoid that, enable "Keep my email addresses private" in GitHub settings and use the `@users.noreply.github.com` address for future commits; rewriting the existing four commits is possible but not necessary, since his GitHub profile already carries the account.
- `data/fixtures/us_engineer.json` contains 60 real job descriptions recorded from public company job-board APIs on 12 Dec 2026, with the source noted inside the file. Public job-ad text, no personal data, attribution kept.
- Repo size 3.1 MB, largest blob 383 KB.

## The last steps, in order

1. Live smoke test, fix whatever the real model trips on.
2. Re-make both samples on live data; re-take the four screenshots.
3. Deploy; put the live URL in the README; verify the URL opens cold.
4. Only with his explicit yes: make the repo public (Joveo requires it).
5. He records the 2-3 minute walkthrough using `docs/walkthrough-script.md`, and he sends the submission email with the repo link, the write-up and the video.
6. He does the Tandem AI interview before 14 Dec 23:30.

## Where things live

```
app/graph.py          the graph: nodes, edges, both pauses
app/models.py         every Pydantic model and the typed state
app/nodes/            one module per step, each a factory taking Deps
app/analysis/         normalisation, dedupe, skills, statistics - no model calls
app/providers.py      Adzuna, Remotive, Fixture behind one interface
app/llm.py            GoogleLLM and StubLLM behind one interface
app/tools/jobs_api.py the jobs search as a LangChain @tool
app/main.py           FastAPI: start, resume, snapshot, brief downloads
app/static/           the UI
evals/                six scenarios with assertions
samples/              the two required sample runs
docs/                 build plan, write-up, walkthrough script, screenshots, eval output
```

## Gotchas worth knowing before editing

- A node that contains `interrupt()` re-runs from its top on resume, so nothing with a side effect may sit above a pause. That is why `clarify_questions` and `clarify_pause` are separate nodes.
- Resume payloads are always non-empty dicts; `None` is not a valid resume value.
- A fresh run needs a fresh `thread_id`; reusing one merges through the reducers instead of resetting.
- `MemorySaver` is per process. Two workers cannot see each other's threads.
- Skill counts come from the model's per-batch extraction. If you change the extraction prompt, re-run `tests/test_skills.py` and the evals, because the counting contract is asserted there.
