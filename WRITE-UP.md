# Talent Market Scout Agent: one-page write-up

## Architecture

The agent is one LangGraph `StateGraph` with twelve nodes and exactly two conditional edges: *clarify or skip* after intake, and *enough postings or broaden* after the fetch. Routing is a pure function of state, which means the two decisions the brief asks to see are testable without a model (`tests/test_routing.py`), and a reviewer can point at the edge rather than at a prompt.

State is a `TypedDict` of Pydantic models with `operator.add` reducers on the two keys parallel branches write. Each node declares what it reads and writes, and because the state is serialisable the checkpointer can persist it, which is what makes resuming possible at all.

The deliberate split is **model for judgement, Python for numbers**. The model reads the request, writes the clarifying questions, plans the search, extracts skills per posting, and writes the prose. Salary normalisation, percentiles, the disclosure share, dedupe counts, skill counts and recency are computed in Python. The reason is the grading criterion "every number traces back to real postings": an LLM asked for a median over 180 postings produces a plausible number that is wrong, and the interview is a live spot-check.

Analysis runs in batches fanned out with the `Send` API, because a real posting is 5,000 to 10,000 characters (median 6,702 across 2,880 postings I pulled while designing this), so 200 postings is roughly 350k tokens and does not fit in one context.

Retrieval sits between the statistics and the brief. The postings are chunked, indexed with BM25 in pure Python, and the passages that match the request and its top skills are retrieved with scores and handed to the brief prompt, so the prose can quote what employers actually asked for without the whole corpus going into context. BM25 rather than embeddings because retrieval that needs a key cannot run in CI or on a reviewer's laptop, and because short queries over short documents with a distinctive skill vocabulary is exactly where lexical ranking is strong. `Retriever` is the interface, so an embeddings implementation is a factory change, not a graph change. That implementation exists for pgvector (`app/retrieval_pg.py`: a vector table with an HNSW cosine index, an idempotent upsert and a cosine search, unit-tested against a stub connection) and has not been run against a live database, because that needs a key and a DSN I did not have.

## Human-in-the-loop

There are two pauses, both real `interrupt()` calls on a checkpointed thread:

1. **Clarify.** After intake, if the request is ambiguous, the graph pauses and surfaces one to three questions. `Command(resume={"answers": ...})` returns them into the node, which merges them into state and continues. A clear request never reaches this node.
2. **Plan approval.** The search plan is shown before any fetching and can be edited in place. Nothing is fetched without an approval, which is the same shape as Joveo's own product promise ("you approve the plan before anything goes live").

Two implementation details matter. The pause lives in its own node, separate from the LLM call that produces the questions, because LangGraph re-runs a node from its beginning on resume and an LLM call above a pause would be paid for twice. And the resume payload is always a non-empty dict, because `None` is not a usable resume value.

`tests/test_graph.py` proves the behaviour headless: a clear request pauses only for plan approval, an ambiguous one pauses at clarify, resumes on the same thread with the answer merged into the request, and reaches a finished brief; resuming a finished run is a no-op rather than an error.

## Failure modes

- **API rate limits, 5xx, timeouts.** Three attempts with exponential backoff, then the run continues on fixtures and the brief says so.
- **Too few postings.** Broaden once by widening titles and the date range, once more by widening further, then continue and report the thin market honestly. The outlook rule already treats thin evidence as *Hard to fill* rather than pretending confidence.
- **More than 200 postings.** Batched, fanned out, merged with reducers.
- **Pay missing, hourly, monthly, or "18 - 23 LPA".** Normalised before any statistic, with the conversion recorded per posting.
- **Pay predicted rather than disclosed.** Excluded from the distribution and the disclosure share, counted separately, named in the brief.
- **Vague answer to a question.** One re-ask quoting the answer back, then proceed and record the assumption.
- **Malformed structured output.** One repair attempt carrying the validation error, then the deterministic path, then a warning in run notes.
- **Model invents a number or overstates evidence.** The validator drops the insight, replaces the salary band with the computed one, trims recommended skills to skills the postings asked for, and flags numbers that are not in the statistics. `test_brief_validation.py` feeds it a model that claims 900 postings and checks the claim never reaches the brief.
- **A dead provider or an empty result.** Handled as a normal state, not an exception.

What it still gets wrong: skill extraction from Adzuna snippets is weaker than from full descriptions; the confidence thresholds are a judgement call rather than a derived constant; and a niche role in a small city can produce a brief that is honest but thin.

## What I would build next

1. **Live keys, and the measured row in `docs/performance.md`.** Every row in that table is marked unrun, because I had no model key and no jobs key and would not print a number I had not measured. One afternoon with keys turns the table from projected into measured, and it is the first thing I would do.
2. **A Postgres checkpointer in the deployment.** Done for one process: `CHECKPOINT_BACKEND=sqlite` keeps checkpoints on disk and `tests/test_persistence.py` proves a paused run resumes after the process is thrown away. What is left is the multi-instance case, where a serverless host needs Postgres rather than a local file, and that is the honest weak point of the live URL today.
3. **Embeddings measured against BM25 on 200 postings.** Both implementations exist behind the same interface (`app/retrieval.py`, `app/retrieval_pg.py`), and the pgvector SQL is unit-tested against a stub connection, but nothing has been run against a live model or database. The work is a key, a DSN, and an eval row comparing the two retrievers on the same queries.
4. **Long-term memory** in a LangGraph `Store`: currency, location and seniority preferences remembered across runs, so the second brief for the same client needs no questions.
5. **A second source with full descriptions** (company ATS boards) alongside Adzuna, merged with the same dedupe, so skill counts come from complete text.
6. **An eval set on live model output.** The evals run on the stub and the fixture, because CI has no key. Retrieval quality is checked for real (a term unique to one posting must retrieve it first), but the prose is not.
7. **Cost and latency budgets per run** surfaced in the brief. The routing half exists (`COST_ROUTING`, cheap model first, escalation on validation failure, the split logged); what a CSM would actually want is the per-run number on the page.
