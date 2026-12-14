# Contributing

Short version: run the tests, keep the numbers computed, and never let a failure look like a success.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # optional: without keys the app runs on the stub and the fixture
```

## What to run before you push

```bash
python -m pytest tests -q       # no network, no keys
python evals/run_evals.py       # six scenarios, 22 assertions
LLM_PROVIDER=stub JOBS_PROVIDER=fixture python scripts/check_config.py
```

CI runs the same three on every push (`.github/workflows/ci.yml`). If you change
the live path, also run one live CLI pass as described in `DEPLOY.md`.

If you touch the UI or the run endpoints, run the browser smoke test too (it needs a
Chrome binary and nothing else):

```bash
uvicorn app.main:app --port 8000 &
python scripts/ui_smoke.py --base-url http://127.0.0.1:8000
```

## The rules this codebase is held to

1. **Numbers are computed, not generated.** Statistics live in `app/analysis/`
   and are pure functions with tests. The model writes prose about them. If the
   model returns a number the statistics cannot support, the brief validator
   drops the claim and records it in the run notes.
2. **Every fallback is visible.** A node that falls back to a deterministic path
   appends to `errors`, which surfaces in the brief's run notes and in the UI. A
   silent fallback is a bug, not a nicety.
3. **Nothing unproven is described as proven.** If a path has not run live, say so
   in the docs and in the README's measurement table. Do not put a number in a document you have not
   measured.
4. **The model and the jobs API stay behind interfaces.** `app/llm.py` and
   `app/providers.py` are the only places that know about a vendor. Tests inject
   the stub and the fixture, which is why CI needs no keys.
5. **Prompt changes bump a version.** `app/prompts/__init__.py` carries a version
   per prompt so a change is visible in the repo.
6. **No secrets in the repo, ever.** Keys live in the environment. `.env` is
   ignored; `.env.example` carries empty values only.
7. **Log shapes, not payloads.** `app/logging.py` emits one JSON line per event.
   Log counts, ids, latencies and outcomes, never posting text or credentials.

## Adding a fixture

Fixtures in `data/fixtures/` are recordings of public job-board responses, with
the source and the recording date inside the file. Keep the attribution and note
the source and recording date in the file when you add a new one.

## Style

No formatter is enforced beyond what the code already does: type hints on public
functions, `from __future__ import annotations`, docstrings that explain *why*
rather than restating the signature.
