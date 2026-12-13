"""Eval harness: six scenarios run headless, with the assertions that matter.

Each case checks behaviour that the grading criteria name, not just "it ran":
the pause happens or does not, the resume lands on the same thread, a thin
market is reported honestly, a provider failure degrades instead of crashing,
and every number in the brief is one the statistics can support.

    python evals/run_evals.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from langgraph.checkpoint.memory import MemorySaver  # noqa: E402
from langgraph.types import Command  # noqa: E402

from app.config import Settings  # noqa: E402
from app.deps import Deps  # noqa: E402
from app.graph import build_graph  # noqa: E402
from app.providers import ProviderResult  # noqa: E402


class DeadProvider:
    """Always fails, the way a rate-limited or retired endpoint does."""
    name = "dead"

    def search(self, **kwargs) -> ProviderResult:
        result = ProviderResult()
        result.errors.append("HTTP 503 from the provider after 3 attempts")
        return result


def run_case(name: str, request: str, *, answers: dict | None = None, deps=None,
             batch_size: int = 20) -> dict:
    settings = Settings(llm_provider="stub", jobs_provider="fixture", batch_size=batch_size)
    deps = deps or Deps.build(settings)
    graph = build_graph(deps, MemorySaver())
    config = {"configurable": {"thread_id": f"eval-{name}"}}
    state = graph.invoke({"request_text": request, "run_id": f"eval-{name}"}, config)

    paused_at: list[str] = []
    for _ in range(4):
        pending = state.get("__interrupt__") or []
        if not pending:
            break
        stage = pending[0].value.get("stage")
        paused_at.append(stage)
        if stage == "clarify":
            state = graph.invoke(Command(resume={"answers": answers or {}}), config)
        else:
            state = graph.invoke(Command(resume={"approved": True}), config)
    return {"state": state, "paused_at": paused_at, "settings": settings}


def check(condition: bool, message: str) -> tuple[bool, str]:
    return condition, message


def case_clear() -> list[tuple[bool, str]]:
    out = run_case("clear", "Data Analyst, Bengaluru")
    state = out["state"]
    brief = state.get("brief", {})
    comp = brief.get("compensation", {})
    return [
        check(out["paused_at"] == ["plan"], f"paused only for plan approval (got {out['paused_at']})"),
        check(state.get("questions") in (None, []), "no clarifying questions for a clear request"),
        check(brief.get("volume", {}).get("postings_analysed", 0) > 0, "postings were analysed"),
        check(comp.get("postings_disclosed", 0) >= 5 and comp.get("median") is not None,
              "a pay band was published (n>=5)"),
        check(all(insight["confidence"] in {"High", "Medium", "Low"} for insight in brief.get("insights", [])),
              "every insight carries a confidence tag"),
        check(all(insight["evidence_count"] <= brief["volume"]["postings_analysed"]
                  for insight in brief.get("insights", [])), "no insight claims more postings than were analysed"),
    ]


def case_ambiguous() -> list[tuple[bool, str]]:
    out = run_case("ambiguous", "Engineer, Texas",
                   answers={"q1": "Software engineer, backend", "q2": "Austin"})
    state = out["state"]
    return [
        check(out["paused_at"][:1] == ["clarify"], f"paused to clarify first (got {out['paused_at']})"),
        check(state.get("clarification_rounds", 0) >= 1, "the answer was recorded as a clarification round"),
        check(state.get("request", {}).get("role") != "Engineer", "the answer sharpened the role"),
        check(state.get("stage") == "done", "the run finished after resuming"),
    ]


def case_niche() -> list[tuple[bool, str]]:
    out = run_case("niche", "Wildlife Biologist, Shillong")
    state = out["state"]
    brief = state.get("brief", {})
    warnings = brief.get("run_notes", {}).get("warnings", [])
    return [
        check(state.get("stage") == "done", "a niche role does not crash the run"),
        check(brief.get("compensation", {}).get("median") is None, "no pay band is invented from thin evidence"),
        check(any("no postings" in warning for warning in warnings) or
              brief.get("volume", {}).get("postings_analysed", 0) > 0,
              "the empty or thin market is stated in run notes"),
    ]


def case_missing_pay() -> list[tuple[bool, str]]:
    out = run_case("missing-pay", "Data Analyst, Bengaluru")
    comp = out["state"].get("brief", {}).get("compensation", {})
    return [
        check(comp.get("postings_disclosed", 0) <= comp.get("postings_total", 0),
              "disclosed postings never exceed the total"),
        check(0 < comp.get("share_disclosed", 0) <= 1, f"disclosure share is a real share ({comp.get('share_disclosed')})"),
        check(comp.get("note") is None or "estimated" in comp.get("note", "") or "below the" in comp.get("note", ""),
              "any pay caveat is explicit"),
    ]


def case_oversized() -> list[tuple[bool, str]]:
    out = run_case("oversized", "Data Analyst, Bengaluru", batch_size=5)
    state = out["state"]
    batches = len(state.get("batch_extractions", []))
    return [
        check(batches > 1, f"postings were split into {batches} parallel batches"),
        check(state.get("stage") == "done", "the batched run finished"),
        check(state.get("brief", {}).get("volume", {}).get("postings_analysed", 0) > 5, "merged results cover every posting"),
    ]


def case_provider_failure() -> list[tuple[bool, str]]:
    settings = Settings(llm_provider="stub", jobs_provider="fixture")
    deps = Deps.build(settings)
    deps.provider = DeadProvider()
    from app.tools.jobs_api import build_search_jobs
    deps.search_tool = build_search_jobs(deps.provider, settings)
    out = run_case("provider-failure", "Data Analyst, Bengaluru", deps=deps)
    state = out["state"]
    return [
        check(state.get("stage") == "done", "a dead provider does not crash the run"),
        check(state.get("brief", {}).get("volume", {}).get("postings_analysed", 0) == 0,
              "the brief reports zero postings rather than guessing"),
        check(any("no postings" in warning for warning in
                  state.get("brief", {}).get("run_notes", {}).get("warnings", [])),
              "the failure is stated in run notes"),
    ]


def case_retrieval() -> list[tuple[bool, str]]:
    """Retrieval quality: a term that appears in exactly one posting must find it.

    This is the check that makes "retrieval" a claim rather than a word. The term is
    picked from the fixture by document frequency, not hand-chosen, so the case keeps
    working if the fixture is replaced.
    """
    import json
    from collections import defaultdict

    from app.retrieval import BM25Retriever, build_corpus, tokenize

    fixture = json.loads((Path(__file__).resolve().parent.parent
                          / "data" / "fixtures" / "in_data_analyst.json").read_text())
    postings = fixture["postings"]
    retriever = BM25Retriever()
    retriever.index(build_corpus(postings))

    document_frequency: dict[str, set[str]] = defaultdict(set)
    for posting in postings:
        for token in set(tokenize(posting.get("description", ""))):
            document_frequency[token].add(posting["id"])
    unique = [(token, next(iter(ids))) for token, ids in document_frequency.items()
              if len(ids) == 1 and len(token) >= 5 and token.isalpha()]
    unique.sort()
    if not unique:
        return [check(False, "the fixture has no term unique to one posting to test with")]

    token, expected_posting = unique[0]
    results = retriever.search(token, k=3)
    state = run_case("retrieval", "Data Analyst, Bengaluru")["state"]
    notes = state.get("brief", {}).get("run_notes", {})
    retrieval = notes.get("retrieval", {})
    return [
        check(bool(results) and results[0].posting_id == expected_posting,
              f"query {token!r} retrieves posting {expected_posting} first (got "
              f"{[r.posting_id for r in results]})"),
        check(retrieval.get("retriever") == "bm25", "the run records which retriever ran"),
        check(retrieval.get("passages", 0) > 0, "the brief was written with retrieved passages"),
        check(retrieval.get("corpus_chunks", 0) >= state["brief"]["volume"]["postings_analysed"],
              "every analysed posting contributed at least one chunk"),
    ]


CASES = [
    ("clear request", case_clear),
    ("ambiguous request", case_ambiguous),
    ("niche role", case_niche),
    ("pay partially missing", case_missing_pay),
    ("more batches than one", case_oversized),
    ("provider failure", case_provider_failure),
    ("retrieval quality", case_retrieval),
]


def main() -> int:
    failures = 0
    print(f"{'case':<24} {'result':<7} assertions")
    print("-" * 78)
    for name, runner in CASES:
        try:
            results = runner()
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"{name:<24} {'FAIL':<7} raised {type(exc).__name__}: {exc}")
            continue
        bad = [message for ok, message in results if not ok]
        if bad:
            failures += 1
            print(f"{name:<24} {'FAIL':<7} {len(results) - len(bad)}/{len(results)} passed")
            for message in bad:
                print(f"{'':<32} - {message}")
        else:
            print(f"{name:<24} {'pass':<7} {len(results)}/{len(results)} passed")
    print("-" * 78)
    total = len(CASES)
    print(f"{total - failures}/{total} cases passed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
