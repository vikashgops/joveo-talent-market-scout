"""FastAPI surface: start a run, resume a paused run, read the result.

The API is deliberately three calls - start, resume, snapshot - because that is
the shape a checkpointed graph with two pauses needs, and because it makes the
human-in-the-loop visible from the outside.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .cache import BriefCache
from .config import Settings
from .deps import Deps
from .graph import build_graph
from .logging import configure_logging, get_logger, log_event
from .providers import provider_status
from .security import ConcurrencyGate, RateLimiter, guard
from .store import RunStore

BASE_DIR = Path(__file__).resolve().parent
SAMPLES_DIR = BASE_DIR.parent / "samples"

settings = Settings.load()
configure_logging(settings.log_level, settings.log_format)
log = get_logger("app")
deps = Deps.build(settings)


def _build_checkpointer():
    """Memory by default; SQLite when the deployment has a disk that persists.

    A paused run lives in the checkpointer, so this decides whether a run survives a
    restart. On a serverless host the filesystem is per-instance, which is why the
    default stays in memory and the deploy notes name a durable backend as the next
    step for real durability.
    """
    if settings.checkpoint_backend == "sqlite":
        from langgraph.checkpoint.sqlite import SqliteSaver

        connection = sqlite3.connect(settings.checkpoint_path, check_same_thread=False)
        return SqliteSaver(connection)
    return MemorySaver()


checkpointer = _build_checkpointer()
graph = build_graph(deps, checkpointer)

RUN_STORE = RunStore(settings.run_store_path if settings.run_store == "sqlite" else ":memory:")
LIMITER = RateLimiter(settings.rate_limit_per_minute)
GATE = ConcurrencyGate(settings.max_concurrent_runs)
#: Finished briefs, so an identical repeat search inside the TTL is instant.
CACHE = BriefCache(settings.brief_cache_ttl_seconds)

# One startup line that says what this process is actually running, so a deploy
# problem ("the host still has no key") is visible without opening the app.
log_event(log, "app.startup", outcome="ready", **settings.describe())

app = FastAPI(title="Talent Market Scout Agent", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

RUNS: dict[str, dict[str, Any]] = {}
#: Background tasks, held so the event loop does not garbage-collect them mid-run.
TASKS: set[asyncio.Task] = set()


class StartRequest(BaseModel):
    request_text: str = Field(min_length=3, max_length=300)


class ResumeRequest(BaseModel):
    payload: dict[str, Any]


def _config(run_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": run_id}}


def _pending_interrupts(run_id: str) -> list[dict[str, Any]]:
    snapshot = graph.get_state(_config(run_id))
    payloads: list[dict[str, Any]] = []
    for task in snapshot.tasks:
        for interrupt in getattr(task, "interrupts", ()) or ():
            payloads.append({"value": interrupt.value, "id": getattr(interrupt, "id", None)})
    return payloads


def _plan_key(request_text: str) -> str:
    """The same words asked of the same provider and model."""
    blob = json.dumps({
        "plan_for": " ".join(str(request_text).lower().split()),
        "provider": deps.provider.name,
        "model": settings.llm_model if settings.google_api_key else "stub",
    }, sort_keys=True, default=str)
    return "plan:" + hashlib.sha256(blob.encode()).hexdigest()[:32]


def _cache_key(run_id: str, payload: dict[str, Any]) -> str:
    """The same request, the same approved plan, the same provider and model."""
    text = " ".join(str(RUNS.get(run_id, {}).get("request_text", "")).lower().split())
    blob = json.dumps({
        "request": text,
        "payload": payload,
        "provider": deps.provider.name,
        "model": settings.llm_model if settings.google_api_key else "stub",
    }, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


#: Keys of a finished snapshot worth replaying from cache; anything about this
#: particular run (ids, timings, busy flags) is rebuilt when it is served.
CACHEABLE_KEYS = ("stage", "request", "search_plan", "plan_approved", "postings_found",
                  "fetch_stats", "volume", "compensation", "skills", "outlook",
                  "brief", "brief_markdown", "errors")


def _snapshot(run_id: str) -> dict[str, Any]:
    replayed = RUNS.get(run_id, {}).get("cached_snapshot")
    if replayed:
        return {**replayed, "run_id": run_id, "busy": False, "pending": [], "error": None,
                "finished": True, "cached": RUNS.get(run_id, {}).get("cached")}
    snapshot = graph.get_state(_config(run_id))
    values = snapshot.values or {}
    busy = bool(RUNS.get(run_id, {}).get("busy"))
    pending = _pending_interrupts(run_id)
    return {
        "run_id": run_id,
        "stage": values.get("stage", "new"),
        "next": list(snapshot.next or ()),
        "request": values.get("request"),
        "ambiguities": values.get("ambiguities", []),
        "questions": values.get("questions", []),
        "answers": values.get("answers", []),
        "search_plan": values.get("search_plan"),
        "plan_approved": values.get("plan_approved"),
        "postings_found": len(values.get("postings", [])),
        "fetch_stats": values.get("fetch_stats", {}),
        "volume": values.get("volume", {}),
        "compensation": values.get("compensation", {}),
        "skills": values.get("skill_stats", []),
        "outlook": values.get("outlook", {}),
        "brief": values.get("brief"),
        "brief_markdown": values.get("brief_markdown"),
        "errors": values.get("errors", []),
        "error": RUNS.get(run_id, {}).get("error"),
        # True while the graph is mid-flight. Without it a client that polls
        # immediately after a resume sees the *previous* interrupt and thinks the
        # run is still paused where it just left.
        "busy": busy,
        "pending": pending,
        "plan_cached": bool(RUNS.get(run_id, {}).get("plan_cached")),
        # A run that was just created has no state yet, and a resume is mid-flight:
        # in both cases there is nothing to call finished. Otherwise the very first
        # poll after a POST would report a finished, empty run.
        "finished": bool(values) and not snapshot.next and not busy and not pending,
    }


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(str(BASE_DIR / "static" / "index.html"))


@app.get("/api/health")
def health() -> JSONResponse:
    health_report = getattr(deps.llm, "health", None)
    return JSONResponse({
        "llm_health": health_report() if callable(health_report) else {"mode": "stub"},
        "auth": {"enabled": bool(settings.demo_access_token),
                 "scheme": "X-Demo-Token header or ?k=" if settings.demo_access_token else "off"},
        "limits": {"requests_per_minute": settings.rate_limit_per_minute,
                   "runs_in_flight": GATE.active,
                   "max_concurrent_runs": settings.max_concurrent_runs},
        "persistence": {"run_store": settings.run_store,
                        "checkpoint_backend": settings.checkpoint_backend,
                        **RUN_STORE.counts()},
        "ok": True,
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
        "llm_stub_reason": settings.llm_stub_reason,
        "llm_usage": (health_report()["usage"] if callable(health_report) else {}),
        "jobs": provider_status(settings),
        "plan_approval_pause": settings.require_plan_approval,
        "batch_size": settings.batch_size,
        "min_postings_for_analysis": settings.min_postings_for_analysis,
        "max_postings": settings.max_postings,
        "runs_in_memory": len(RUNS),
        "brief_cache": CACHE.stats(),
    })


@app.post("/api/runs")
async def start_run(body: StartRequest, request: Request) -> JSONResponse:
    guard(request, expected_token=settings.demo_access_token, limiter=LIMITER)
    if not GATE.acquire():
        raise HTTPException(status_code=429,
                            detail=f"the demo is already running {GATE.limit} analyses; try again shortly",
                            headers={"Retry-After": "30"})
    run_id = f"run-{uuid.uuid4().hex[:12]}"
    RUNS[run_id] = {"created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "request_text": body.request_text,
                    "started_monotonic": time.monotonic()}
    RUN_STORE.create(run_id, body.request_text)
    log_event(log, "run.start", run_id=run_id, detail=f"request_chars={len(body.request_text)}")
    # Return at once and let the client poll: a live run takes about ten seconds on the
    # recorded dataset and longer against a live jobs API, and a request that blocks for
    # that long cannot show progress or survive a slow host.
    RUNS.setdefault(run_id, {})["busy"] = True
    # An identical request asked a moment ago already has a plan; reuse it so the
    # repeat gets to the approval pause without another model call.
    plan_hit = CACHE.get(_plan_key(body.request_text))
    RUNS[run_id]["plan_cached"] = bool(plan_hit)
    initial: dict[str, Any] = {"request_text": body.request_text, "run_id": run_id}
    if plan_hit and plan_hit.snapshot.get("plan"):
        initial["cached_plan"] = plan_hit.snapshot["plan"]
    task = asyncio.create_task(_drive(run_id, initial))
    TASKS.add(task)
    task.add_done_callback(TASKS.discard)
    return JSONResponse(_snapshot(run_id))


@app.post("/api/runs/{run_id}/resume")
async def resume_run(run_id: str, body: ResumeRequest, request: Request) -> JSONResponse:
    guard(request, expected_token=settings.demo_access_token, limiter=LIMITER)
    if run_id not in RUNS:
        raise HTTPException(status_code=404, detail="unknown run")
    if not body.payload:
        raise HTTPException(status_code=400, detail="resume payload must not be empty")
    log_event(log, "run.resume", run_id=run_id, detail=f"keys={','.join(sorted(body.payload))}")
    key = _cache_key(run_id, body.payload)
    RUNS.setdefault(run_id, {})["cache_key"] = key
    hit = CACHE.get(key)
    if hit is not None:
        # The plan was shown and approved as usual; only the expensive part is reused,
        # and the snapshot says so, so nobody is told a fresh run happened.
        GATE.release()
        RUNS[run_id].update(
            busy=False,
            cached={"hit": True, "age_seconds": round(hit.age_seconds, 1),
                    "source_run_id": hit.source_run_id,
                    "saved_seconds": round(hit.elapsed_seconds, 1)},
            cached_snapshot={k: hit.snapshot.get(k) for k in CACHEABLE_KEYS},
        )
        RUN_STORE.update(run_id, status="finished", stage=hit.snapshot.get("stage", "done"),
                         postings=hit.snapshot.get("postings_found", 0))
        log_event(log, "run.cached", run_id=run_id, stage="cached", outcome="hit",
                  detail=f"source={hit.source_run_id} age_s={round(hit.age_seconds, 1)}")
        return JSONResponse(_snapshot(run_id))
    RUNS.setdefault(run_id, {})["busy"] = True
    # The rest of the run happens inside this request. On a serverless host a task
    # left running after the response is frozen between polls, which was costing
    # several seconds of wall time that no model call accounted for; finishing here
    # means the answer arrives when the work does.
    await _drive(run_id, Command(resume=body.payload))
    return JSONResponse(_snapshot(run_id))


async def _drive(run_id: str, input_or_command: Any) -> None:
    """Run the graph off the request path and record any failure on the run."""
    try:
        await run_in_threadpool(graph.invoke, input_or_command, _config(run_id))
    except Exception as exc:  # noqa: BLE001 - surfaced to the client as run.error
        RUNS.setdefault(run_id, {})["error"] = f"{type(exc).__name__}: {exc}"
        log_event(log, "run.failed", level=40, run_id=run_id, outcome="error",
                  reason=type(exc).__name__, detail=str(exc)[:300])
        RUN_STORE.update(run_id, status="failed", error=f"{type(exc).__name__}: {str(exc)[:300]}")
        return
    finally:
        RUNS.setdefault(run_id, {})["busy"] = False
        GATE.release()
    snapshot = _snapshot(run_id)
    usage = getattr(deps.llm, "usage_summary", lambda: {})()
    RUN_STORE.update(
        run_id,
        status="paused" if snapshot["pending"] else "finished",
        stage=snapshot["stage"],
        postings=snapshot["postings_found"],
        tokens=usage.get("tokens_total", 0),
        model_calls=usage.get("calls", 0),
    )
    paused_on_plan = any((item.get("value") or {}).get("stage") == "plan"
                         for item in snapshot["pending"])
    if paused_on_plan and snapshot.get("search_plan"):
        elapsed_plan = time.monotonic() - RUNS.get(run_id, {}).get(
            "started_monotonic", time.monotonic())
        CACHE.put(_plan_key(RUNS.get(run_id, {}).get("request_text", "")),
                  {"plan": snapshot["search_plan"]},
                  source_run_id=run_id, elapsed_seconds=elapsed_plan)
    if snapshot["finished"] and snapshot.get("brief") and RUNS.get(run_id, {}).get("cache_key"):
        elapsed = time.monotonic() - RUNS[run_id].get("started_monotonic", time.monotonic())
        CACHE.put(RUNS[run_id]["cache_key"],
                  {k: snapshot.get(k) for k in CACHEABLE_KEYS},
                  source_run_id=run_id, elapsed_seconds=elapsed)
    log_event(log, "run.paused" if snapshot["pending"] else "run.finished", run_id=run_id,
              stage=snapshot["stage"], postings=snapshot["postings_found"])


@app.get("/api/runs")
def list_runs(limit: int = 20) -> JSONResponse:
    """The runs this deployment has handled, newest first, from the store."""
    rows = RUN_STORE.recent(max(1, min(limit, 100)))
    return JSONResponse({"count": len(rows), "runs": rows})


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> JSONResponse:
    if run_id not in RUNS:
        raise HTTPException(status_code=404, detail="unknown run")
    return JSONResponse(_snapshot(run_id))


@app.get("/api/runs/{run_id}/brief.json")
def brief_json(run_id: str) -> JSONResponse:
    brief = _snapshot(run_id).get("brief")
    if not brief:
        raise HTTPException(status_code=404, detail="this run has no brief yet")
    return JSONResponse(brief)


@app.get("/api/runs/{run_id}/brief.md", response_class=PlainTextResponse)
def brief_markdown(run_id: str) -> PlainTextResponse:
    markdown = _snapshot(run_id).get("brief_markdown")
    if not markdown:
        raise HTTPException(status_code=404, detail="this run has no brief yet")
    return PlainTextResponse(markdown, media_type="text/markdown; charset=utf-8")


@app.get("/api/samples")
def list_samples() -> JSONResponse:
    samples = []
    if SAMPLES_DIR.exists():
        for folder in sorted(SAMPLES_DIR.iterdir()):
            brief_path = folder / "brief.json"
            if not brief_path.exists():
                continue
            try:
                brief = json.loads(brief_path.read_text())
            except json.JSONDecodeError:
                continue
            samples.append({
                "name": folder.name,
                "request": brief.get("request", {}),
                "summary": brief.get("summary", ""),
                "postings": brief.get("volume", {}).get("postings_analysed", 0),
                "outlook": brief.get("hiring_outlook"),
            })
    return JSONResponse({"count": len(samples), "samples": samples})


@app.get("/api/samples/{name}")
def get_sample(name: str) -> JSONResponse:
    if not name.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(status_code=400, detail="bad sample name")
    folder = SAMPLES_DIR / name
    if not folder.exists():
        raise HTTPException(status_code=404, detail="unknown sample")
    brief = json.loads((folder / "brief.json").read_text())
    markdown = (folder / "brief.md").read_text()
    questions = json.loads((folder / "questions.json").read_text()) if (folder / "questions.json").exists() else {}
    return JSONResponse({"name": name, "brief": brief, "brief_markdown": markdown, "questions": questions})
