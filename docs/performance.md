# Performance: what a run actually costs

Two sets of measurements, both from run logs and the `run-meta.json` written next to each sample.
Nothing here is estimated unless the row says so.

- **14 December 2026, `gemini-3.5-flash-lite`**, the model the code defaults to now. These rows are
  the ones that matter: they are what a reviewer gets today.
- **13 December 2026, `gemini-3.5-flash`**, kept for history. That model accepts a key but never
  answered a `generateContent` request in three attempts of 45 s each, which is why the default
  moved.

## A full run, measured today

Fixture job data, `python scripts/run_cli.py --auto-approve-plan`, live model:

| Run | Postings analysed | Wall time | Model calls | Tokens in / out | If billed | Status |
| --- | --- | --- | --- | --- | --- | --- |
| Data Analyst, Bengaluru (sample 1) | 21 | 8.4 s | 8 | 7,196 / 1,897 | $0.0069 | measured |
| Data Analyst, India (sample 2) | 34 | 9.5 s | 9 | 9,446 / 2,773 | $0.0098 | measured |
| Data Analyst, Bengaluru (repeat, same day) | 21 | 11.0 s | 7 | 7,213 / 1,978 | $0.0071 | measured |
| Engineer, Texas, ambiguous request | 42 | 10.2 s | 9 | about 30k / 6k | about $0.024 | measured |
| 200 postings | 200 | about 60-120 s | about 15 | about 40-55k in | about $0.03 | **projected, not measured** |
| embeddings retriever | - | - | one more call per query | unknown | unknown | **not run** |

Cost is computed from the published price list for `gemini-3.5-flash-lite` ($0.30 per million input
tokens, $2.50 per million output tokens, checked on 14 December 2026 at
https://ai.google.dev/gemini-api/docs/pricing). That page also lists the free tier for this model as
free of charge for input and output, which is the tier this key is on: today's session made about
sixty generate-content calls across runs, checks and probes without a quota error, so the run cost
was $0.

The variance between the two Bengaluru rows (8.4 s and 11.0 s, 8 calls and 7) is the live model
choosing a different number of title variants, not a code change.

## The same run after the caching and timeout pass, measured on the deployment

Three runs back to back against https://joveo-talent-scout-lovat.vercel.app on 14 December, with the
live model and the recorded postings, timed from the browser's side of the API:

| Run | Time to the approval pause | Approve to brief | Total | What came back |
| --- | --- | --- | --- | --- |
| Data Analyst, Bengaluru (cold) | 6.9 s | 8.3 s | 15.1 s | 20 postings analysed, live model |
| Data Analyst, Chennai (cold) | 3.1 s | 10.8 s | 13.9 s | 20 postings analysed, live model |
| Data Analyst, Bengaluru (repeat, 17 s later) | 2.3 s | 0.2 s | 2.5 s | the same brief, marked as cached |

Two honest readings of that table:

- The cache is the change that actually shows: a repeat of the same role and location returns the
  finished brief in 0.2 s instead of 8-11 s, because the plan and the brief are kept for ten minutes.
  The page says when a brief came from cache.
- Cutting the default target from 60 postings to 15, and fetching job-board titles in parallel, did
  **not** move the cold number: before this pass the same flow measured 13.8 s and 11.9 s on the
  same deployment, and the spread between runs is larger than the change. The timings say why: the
  wall time is model latency in three calls (intake, plan, brief), not the number of postings. A cold
  run would only get faster by merging intake and planning into one call or by asking for a shorter
  brief, and neither is done. The parallel fetch matters for a live Adzuna key, where each title is
  an HTTP round trip; on the recorded dataset there is no network to save.

A single model call now times out at 20 s with one retry instead of 60 s with two, so the worst case
for one call is under a minute instead of three. If a run stops reporting progress, the page says so
and offers a restart instead of spinning.

## After the deterministic parse and the synchronous resume, measured on the deployment

Same three runs, same deployment, after the pass that removed the planning model call, capped the
brief's output, and moved the work inside the resume request:

| Run | Time to the approval pause | Approve to brief | Total |
| --- | --- | --- | --- |
| Data Analyst, Bengaluru (cold) | 1.4 s | 7.0 s | 8.4 s |
| Data Analyst, Chennai (cold) | 1.0 s | 5.1 s | 6.1 s |
| Data Analyst, Bengaluru (repeat, 7 s later) | 0.5 s | 0.2 s | 0.7 s, cached |

What changed, in order of how much it moved:

1. **Planning stopped calling a model.** A request shaped like a role, a comma and a place is read
   by rule (`app/analysis/parse.py`) and the plan comes with it: the pause fell from 3-7 s to about
   one second. A generic role ("Engineer, Bengaluru"), a country with no city ("Data Analyst,
   India") or a question still goes to the model, which is what the ambiguous-request eval checks.
2. **The brief was asked for a fixed short shape and caps its own output at 700 tokens.** In the
   deployment log that call is now 1.4-1.7 s.
3. **The resume request does the work.** The log said the brief call was 1.4-1.7 s and extraction
   2-6 s while the browser waited 10-14 s; the rest was the host freezing a background task between
   polls. With the graph finishing inside the request, the wait is the work. The trade is one HTTP
   request held for 5-7 s, which is inside the host's limit but is the thing to watch if the model
   slows down.

A run now makes four model calls instead of eight, and about 6,100 tokens instead of 9,000.

## A note on the regenerated samples

The three samples in `samples/` were regenerated on 14 December at 17:54 IST with the money formatter
in place. The provider was throttling during that window (the same key returned 429 for a burst of
runs a minute earlier), and the recorded wall times are 16.6 s, 34.0 s and 19.3 s. Those numbers are
the provider's latency on a throttled free tier, not the pipeline's: the same flow measured 6.1 s to
8.4 s on the deployment twenty minutes earlier, and `run-meta.json` records what each run actually
took. The tokens and model-call counts in the samples are unaffected.

## Where the time goes

Per-call latency from the structured log (`llm.structured` lines carry `latency_ms`, `tokens_in`
and `tokens_out`):

| Step | Carries | Latency (13 Dec, `gemini-3.5-flash`) | Latency (14 Dec, `gemini-3.5-flash-lite`) |
| --- | --- | --- | --- |
| Intake (`RequestParse`) | the request | 2.2 - 5.0 s | 1.0 s |
| Plan (`SearchPlan`) | the request | 2.5 - 3.0 s | 3.5 s |
| Fetch tool loop (2 rounds) | 6 title variants | 4.2 - 5.9 s | the rest of the 11.0 s run |
| Analysis (`BatchExtraction`) | 17-20 postings, 2,500 chars each | 17.3 s | 0.8 s and 2.6 s for the two batches |
| Brief (`BriefDraft`) | statistics plus retrieved passages | 7.9 s | 1.3 s |

The analysis batch dominates because it is the only call that carries posting text. At
`BATCH_SIZE=20` a 200-posting run is ten batches; LangGraph fans them out with `Send`, so wall time
is set by the slowest few batches rather than their sum.

## What a 200-posting run would cost (projection, marked as one)

Not measured. The projection from the rows above, at `BATCH_SIZE=20`: ten analysis batches plus
intake, plan, fetch and brief, about 40,000 to 55,000 input tokens and 8,000 to 12,000 output
tokens, and roughly 60 to 120 seconds of wall time depending on how many batches run at once.

This paragraph gets replaced with a measured row the first time a 200-posting run is made. Until
then, treat it as an estimate and say so if you quote it.

## The failure mode worth knowing

`gemini-3.5-flash` hangs rather than erroring: the request returns no bytes at all, so the client
sits until `LLM_TIMEOUT` (60 s by default) and then falls back, leaving a degraded-run banner and a
run-notes entry. That is the designed behaviour for a failing provider, and it is why the default
model is the lite one that answers in a second.
