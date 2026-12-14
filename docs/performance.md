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
