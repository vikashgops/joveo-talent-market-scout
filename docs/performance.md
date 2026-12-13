# Performance: what a run actually costs

Measured on 13 December 2026, `gemini-3.5-flash`, one machine, one API key.
Every number below comes from a run log or from `run-meta.json` written next to
each sample. Nothing here is estimated unless it says so.

## A full run

Fixture job data, `python scripts/run_cli.py --auto-approve-plan`, one analysis
batch:

| Run | Postings | Wall time | Model calls | Tokens (in / out) | Status |
| --- | --- | --- | --- | --- | --- |
| before the analysis fix | 20 | 29.2 s | 7 | 3,766 / 4,215 | measured |
| after the analysis fix | 17 | 35.5 s | 5 | not split at the time | measured |
| 200 postings | 200 | about 60-120 s | about 15 | about 40-55k in | **projected, not measured** |
| embeddings retriever | - | - | one more call per query | unknown | **not run, needs a key** |

Both runs used the same code path a deployed app uses: live model, tool loop,
batched analysis, brief plus validator.

## Where the time goes

Per-call latency on the same model, from the structured log (`llm.structured`
lines carry `latency_ms`, `tokens_in` and `tokens_out`):

| Step | Postings in the call | Latency |
| --- | --- | --- |
| Intake (`RequestParse`) | 1 request | 2.2 - 5.0 s |
| Plan (`SearchPlan`) | 1 request | 2.5 - 3.0 s |
| Fetch tool loop (2 rounds) | 6 title variants | 4.2 - 5.9 s |
| Analysis (`BatchExtraction`) | 17 postings, 2,500 chars each | 17.3 s |
| Brief (`BriefDraft`) | statistics only | 7.9 s |
| Brief, after a failed validation (repair round) | statistics only | 12.6 s |

The analysis batch dominates because it is the only call that carries posting
text. At `BATCH_SIZE=20`, a 200-posting run is ten batches. Sequentially that is
about ten times 17.3 s, but LangGraph fans the batches out with `Send`, so the
wall time is set by the slowest few batches rather than their sum.

## What a 200-posting run would cost (projection, marked as one)

Not measured: no key with enough quota has been available for a 200-posting run
yet. The projection from the numbers above, at `BATCH_SIZE=20`:

- 10 analysis batches plus intake, plan, fetch and brief: about 40,000 to 55,000
  input tokens and 8,000 to 12,000 output tokens in total, since a 2,500-character
  posting is roughly 600 tokens.
- Wall time of roughly 60 to 120 seconds depending on how many batches run at once
  and how fast the provider answers.

This paragraph gets replaced with a measured row as soon as a paid key exists to
run it. Until then, treat it as an estimate and say so if you quote it.

## Quota is the real limit, not speed

The free tier allows **20 generate-content requests per day per model**. One run
costs 5 to 7 requests, so a free key allows about three runs a day. A key in a
project with billing enabled removes that ceiling; at the token counts above a
run costs a fraction of a cent.

When the quota does run out mid-run, the app does not fail: the step that was
refused falls back, the 429 lands in the brief's run notes and in the banner the
UI shows above a degraded brief.
