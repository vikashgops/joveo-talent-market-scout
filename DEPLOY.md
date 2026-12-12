# Deploy checklist

## Why Render and not Vercel

The agent pauses mid-run and resumes later, which needs a process that keeps its checkpointer between two HTTP requests. On Vercel each request may land on a different instance, so `MemorySaver` would be empty and the resume would fail; the free tier also caps execution time well below a batched analysis. Render (or Hugging Face Spaces) runs one long-lived Python process, which is the shape this app needs.

## Option A: Render, free web service

**What it needs from him:** a Render account signed in with GitHub (free, no card), and permission to connect the `joveo-talent-market-scout` repo.

1. Render dashboard, New, Web Service, connect the repo.
2. Runtime Python 3, build command `pip install -r requirements.txt`,
   start command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
3. Environment variables:
   - `GOOGLE_API_KEY` (secret)
   - `LLM_PROVIDER=google`
   - `LLM_MODEL=gemini-2.5-flash`
   - `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` (secrets)
   - `JOBS_PROVIDER=auto`
   - `PUBLIC_DEMO=false`
4. Health check path `/api/health`.
5. Free instances sleep after about 15 minutes idle, so the first request can take 50 seconds. Say so if the link is shared.

**Verify before it counts as deployed**
- `/api/health` returns `llm_provider: "google"`, `jobs.provider: "adzuna"`, `jobs.degraded: false`.
- Open the URL, run "Data Analyst, Bengaluru": the plan card appears, approve it, a brief renders with real company names.
- The header badges must not say "offline fixture data" or "stub model, no API key".
- `/api/samples` lists the two samples and both open.
- On a phone: the stage strip, the question card and the brief all fit without horizontal scrolling.

## Option B: Hugging Face Spaces (Docker)

**What it needs from him:** an HF account, and the Space created as public (free CPU).

1. Add a `Dockerfile` that installs `requirements.txt` and runs
   `uvicorn app.main:app --host 0.0.0.0 --port 7860`.
2. Set the same environment variables as secrets in the Space settings.
3. Free Spaces sleep after inactivity; the first load takes about a minute.

## Both options

- Never commit keys. They live in the host's environment only.
- The deployed app holds paused runs in memory, so a redeploy drops them. Acceptable for a demo; say it in the README if it matters.
- After deploying, add the live URL to the README and to the top of `docs/write-up.md`.
- Re-check the four screenshots against the deployed app so the images match what a reviewer will see.
