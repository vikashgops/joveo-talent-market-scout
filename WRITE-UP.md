# Talent Market Scout Agent

## Architecture

One LangGraph `StateGraph`, twelve nodes, two conditional edges: *clarify or skip* after intake, and
*enough postings or broaden* after the fetch. Both decisions are pure functions of state, so they are
tested without a model (`tests/test_routing.py`) and a reviewer can point at the edge rather than at a
prompt.

State is a `TypedDict` of Pydantic models, with `operator.add` reducers on the two keys the parallel
branches write. It is serialisable, which is what lets the checkpointer persist a paused run.

The split is **model for judgement, Python for numbers**. The model reads the request, writes the
questions, plans the search, extracts skills per posting and drafts the prose. Salary normalisation,
percentiles, the disclosure share, dedupe counts, skill counts and recency are computed in Python,
because "every number traces back to real postings" is graded and spot-checked live. Analysis runs in
batches fanned out with the `Send` API: a real posting runs 5,000 to 10,000 characters, so 200 do not
fit in one context.

Retrieval sits between the statistics and the brief: postings are chunked, indexed with BM25 in pure
Python, and the matching passages go to the brief prompt with their scores. BM25 because retrieval
that needs a key cannot run in CI or on a reviewer's laptop. `Retriever` is an interface, so an
embeddings retriever is a factory change; a pgvector one exists and is unit-tested against a stub
connection, but has not run against a database.

## Human-in-the-loop

Two pauses, both real `interrupt()` calls on a checkpointed thread. **Clarify:** an ambiguous request
("Engineer, Texas") pauses with one to three questions, and `Command(resume={"answers": ...})` merges
them into state and continues; a clear request never reaches the node. **Plan approval:** the search
plan is shown and editable before anything is fetched.

Each pause lives in its own node, separate from the model call that produces the questions, because
LangGraph re-runs a node from its start on resume and a model call above a pause would be paid for
twice. The resume payload is always a non-empty dict, because `None` is not a usable resume value.
`tests/test_graph.py` proves both pauses headless, and `tests/test_persistence.py` resumes a paused
run after the process is thrown away.

## Failure modes

- **Rate limits, 5xx, timeouts:** three attempts with backoff, then continue and say so.
- **Too few postings:** broaden titles and dates, twice at most, then report the thin market; the
  outlook rule already treats thin evidence as *Hard to fill*.
- **More than 200 postings:** batched, fanned out, merged with reducers.
- **Pay missing, hourly, monthly or "18 - 23 LPA":** normalised before any statistic; predicted pay is
  excluded from the distribution and named in the brief.
- **Malformed structured output:** one repair attempt carrying the validation error, then the
  deterministic path, then a warning in run notes.
- **The model invents a number:** the validator drops the insight, replaces the band with the computed
  one and flags any number not in the statistics (`test_brief_validation.py`).
- **A free-tier rate limit:** 429s are waited out with two short backoffs; if the model still refuses,
  the search tool is called directly so postings still arrive, and the prose falls back to the
  deterministic summary, with run notes naming what was not model-written. The cost is real: the
  fallback prose is flatter and says less than a model-written brief.

What it still gets wrong: skill extraction from Adzuna snippets is weaker than from full
descriptions; the confidence thresholds are a judgement call; and the recorded US postings carry no
pay and few recognisable skills, so that sample brief is sparse by design.

## What I would build next

1. **A Postgres checkpointer in the deployment.** SQLite is proven (`CHECKPOINT_BACKEND=sqlite`); the
   multi-instance case needs Postgres, and that is the honest weak point of the live URL.
2. **A live Adzuna key**, so the samples stop saying "recorded postings".
3. **Embeddings measured against BM25** on the same queries.
4. **Long-term memory** in a LangGraph `Store`: currency, location and seniority across runs.
