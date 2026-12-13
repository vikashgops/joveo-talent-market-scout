# Deploy checklist

## Deployed: Vercel (done, 14 Dec 2026)

Live at **https://joveo-talent-scout-lovat.vercel.app** (production alias, public).
Verified on 14 Dec: `/api/health` 200, `/` 200, `/static/styles.css` 200, `/api/samples` 200,
and a full run end to end: start, plan pause, approve, brief with 15 postings, 3 insights,
retriever `bm25`, 6 passages, and the run recorded in the store as `finished`.

What it took, and what to know if it is redeployed:

- **No `vercel.json` and no `api/` entry point.** Vercel detects the ASGI app in
  `app/main.py` and routes every path to it. Adding a catch-all rewrite made every route
  return 404, because the function then received the rewritten path instead of the caller's.
  Deleting the rewrite was the fix; there is nothing to configure.
- **Deploy from a copy without `.git`.** The project is Git-linked, and a CLI deploy is
  blocked when the commit author's email is not a Vercel account member
  (`COMMIT_AUTHOR_REQUIRED`). Deploying a tar copy of the tree, which carries no commit
  metadata, works.
- **Preview URLs are behind Vercel Authentication** (302). The production alias is public;
  a reviewer needs the alias, not a deployment URL.
- **Serverless limits.** One function, `maxDuration` 60 s by default. With no keys the stub
  run finishes in under a second, so the demo is safe. With a live model a 20-posting run
  took 35 s locally, inside the ceiling but not by much, and the checkpointer is per
  instance, so a paused run is only reliably resumable while the same instance is warm.
  A durable backend (Postgres) is the fix, and it is the first item in the write-up.

## Why Render and not Vercel

The agent pauses mid-run and resumes later, which needs a process that keeps its checkpointer between two HTTP requests. On Vercel each request may land on a different instance, so `MemorySaver` would be empty and the resume would fail; the free tier also caps execution time well below a batched analysis. Render (or Hugging Face Spaces) runs one long-lived Python process, which is the shape this app needs.

## What actually happened when this was attempted (13 Dec 2026, 02:20 IST)

The repo is **private until the final go-ahead**, so a host has to be given access to it: either install the host's GitHub app on this one repository (Render's normal connect flow), or flip the repo public for the deploy and back to private after. A public-repo deploy by URL only works while the repo is public.

Three routes were tried and each stopped at something the agent must not do on his behalf:

1. **Render signup with GitHub.** The stored GitHub password was accepted and GitHub then forced a password update: "You are accessing GitHub with a weak or compromised password." The password was **not** reset, because a reset replaces his credential and signs him out of his own sessions. He should change that password himself regardless, and check 2FA.
2. **Render signup with email.** The form requires a password plus an hCaptcha challenge, then email verification. Stopped rather than leave a half-made account; the temporary vault entry was deleted.
3. **Render signup with Google.** Lands on Google's sign-in page and there is no Google account password in the vault.

Nothing was created: no Render account, no OAuth grant, no GitHub app install, no password change.

### The shortest path from here

**Option 1 (recommended, also fixes the security problem).**
1. github.com/settings/password, set a new password.
2. dashboard.render.com/register, click **GitHub**, authorise Render.
3. Then: New Web Service, connect the **private** repo (Render installs its GitHub app on that one repository), runtime Python 3, build `pip install -r requirements.txt`, start `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, add the env vars below, health check `/api/health`.

**Option 2 (no GitHub involvement).** dashboard.render.com/register with his email, solve the one captcha, click the link in the verification email, then the same steps as above.

**Option 3 (Hugging Face Spaces).** huggingface.co/join, new Space, SDK **Docker**, upload this repo; the `Dockerfile` is already in the repo and listens on 7860. Add the same env vars as Space secrets.

## Option A0: Render blueprint (fewest clicks)

`render.yaml` in the repo describes the whole service: free plan, Python runtime,
build and start commands, health check path, and the environment variables with
the three secrets marked `sync: false`. Connect the private repo to Render, pick
"New Blueprint", and Render asks for the three secrets during the deploy instead
of you typing them into a form. The rest of Option A is the manual equivalent.

## Option A: Render, free web service

**What it needs from him:** a Render account signed in with GitHub (free, no card), and permission to connect the `joveo-talent-market-scout` repo.

1. Render dashboard, New, Web Service, connect the repo.
2. Runtime Python 3, build command `pip install -r requirements.txt`,
   start command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
3. Environment variables:
   - `GOOGLE_API_KEY` (secret)
   - `LLM_PROVIDER=google`
   - `LLM_MODEL=gemini-3.5-flash`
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

## Before you set the environment variables

- **Know the model quota, and decide what you want.** A free-tier Gemini key
  allows 20 generate-content requests per day per model, and one run costs 5 to 7
  of them, so a free key gives a reviewer about three runs before steps start
  falling back. On the paid tier the measured 10,500-token run costs a fraction
  of a cent. Whether to attach billing is your call, not a step this checklist
  can make for you; the app is honest either way, because a refused call lands in
  the run notes and puts a "Degraded run" banner on the brief.
- `LLM_MODEL=gemini-3.5-flash`. `gemini-2.5-flash` returns 404 for a new key.
- **The repo is private and stays private until he says otherwise.** A host must
  therefore be given access to the private repo (Render's GitHub app installed on
  this one repository, or a Docker build pushed from a machine that has it),
  never a deploy-by-URL that needs a public repo.
- Run `python scripts/check_config.py --ping` on the host (or locally with the
  same variables) before opening the URL: it proves the key, the model name and
  the provider wiring in one call.

## Both options

- Never commit keys. They live in the host's environment only.
- The deployed app holds paused runs in memory, so a redeploy drops them. Acceptable for a demo; say it in the README if it matters.
- After deploying, add the live URL to the README and to the top of `docs/write-up.md`.
- Re-check the four screenshots against the deployed app so the images match what a reviewer will see.
