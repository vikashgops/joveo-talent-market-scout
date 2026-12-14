"""Run the agent headless and save a sample run."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from langgraph.checkpoint.memory import MemorySaver  # noqa: E402
from langgraph.types import Command  # noqa: E402

from app.config import Settings  # noqa: E402
from app.deps import Deps  # noqa: E402
from app.graph import build_graph  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True)
    parser.add_argument("--answers", default="{}")
    parser.add_argument("--auto-approve-plan", action="store_true")
    parser.add_argument("--out", required=True)
    parser.add_argument("--llm", default=None)
    parser.add_argument("--jobs", default=None)
    args = parser.parse_args()

    settings = Settings.load()
    if args.llm:
        object.__setattr__(settings, "llm_provider", args.llm)
    if args.jobs:
        object.__setattr__(settings, "jobs_provider", args.jobs)
    if settings.llm_provider == "google" and not settings.google_api_key:
        object.__setattr__(settings, "llm_provider", "stub")

    deps = Deps.build(settings)
    graph = build_graph(deps, MemorySaver())
    started = time.perf_counter()
    config = {"configurable": {"thread_id": "cli-" + args.request[:24].replace(" ", "-").replace(",", "")}}

    state = graph.invoke({"request_text": args.request, "run_id": config["configurable"]["thread_id"]}, config)
    asked, rounds = [], 0
    while True:
        pending = state.get("__interrupt__") or []
        if not pending:
            break
        payload = pending[0].value
        if payload.get("stage") == "clarify" and rounds < 2:
            # Record what was asked and what was answered: the assessment asks for the
            # questions the agent asked, and an answer without its question is half a record.
            answers = json.loads(args.answers)
            asked.append({
                "round": rounds + 1,
                "questions": payload.get("questions", []),
                "answers_given": [{"id": key, "answer": value} for key, value in answers.items()],
            })
            state = graph.invoke(Command(resume={"answers": answers}), config)
            rounds += 1
            continue
        if payload.get("stage") == "plan":
            state = graph.invoke(Command(resume={"approved": bool(args.auto_approve_plan)}), config)
            continue
        break

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "request.txt").write_text(args.request + "\n")
    (out / "questions.json").write_text(json.dumps(asked, indent=2))
    elapsed = time.perf_counter() - started
    usage = getattr(deps.llm, "usage_summary", lambda: {})()
    meta = {
        "request": args.request,
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model if settings.llm_provider == "google" else "stub",
        "jobs_provider": deps.provider.name,
        "batch_size": settings.batch_size,
        "wall_seconds": round(elapsed, 1),
        "llm_calls": usage.get("calls"),
        "tokens_in": usage.get("tokens_in"),
        "tokens_out": usage.get("tokens_out"),
        "tokens_total": usage.get("tokens_total"),
        "postings_analysed": (state.get("brief") or {}).get("run_notes", {}).get("postings_analysed"),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "run-meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    if state.get("brief"):
        (out / "brief.json").write_text(json.dumps(state["brief"], indent=2))
        (out / "brief.md").write_text(state.get("brief_markdown", ""))
        notes = state["brief"].get("run_notes", {})
        print(f"saved {out} · {notes.get('postings_analysed')} postings · {len(state['brief'].get('insights', []))} insights")
    else:
        print(f"did not finish; state: {state.get('stage')}")
    print(f"{meta['llm_model']} · {meta['jobs_provider']} · {elapsed:.1f}s · "
          f"{usage.get('tokens_total') or 0} tokens · {usage.get('calls') or 0} model calls")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
