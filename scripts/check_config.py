"""Check the environment before the app serves a request.

    python scripts/check_config.py          # validate and print what this process would run
    python scripts/check_config.py --ping   # also make one tiny live model call

Exit codes: 0 ready, 1 the configuration is wrong (the message names the
variable), 2 the configuration is valid but the live model call failed.

This is the check to run on a fresh host right after setting the environment
variables and before opening the URL: it catches a missing key, a retired model
name and a typo in a numeric limit, all of which would otherwise surface as a
quietly degraded run.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import ConfigError, Settings  # noqa: E402
from app.deps import Deps  # noqa: E402
from app.models import RequestParse  # noqa: E402
from app.providers import provider_status  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ping", action="store_true", help="make one small live model call")
    args = parser.parse_args()

    try:
        settings = Settings.load()
    except ConfigError as exc:
        print(f"CONFIG ERROR: {exc}", file=sys.stderr)
        return 1

    deps = Deps.build(settings)
    report = {
        "settings": settings.describe(),
        "jobs": provider_status(settings),
        "degraded": bool(settings.llm_stub_reason) or provider_status(settings)["degraded"],
    }
    print(json.dumps(report, indent=2))

    if args.ping:
        if settings.llm_provider != "google":
            print("\nno live model to ping: LLM_PROVIDER resolved to the stub", file=sys.stderr)
            return 2
        try:
            parsed = deps.llm.structured(
                system="You parse a hiring request into structured fields.",
                user="Data Analyst, Bengaluru",
                schema=RequestParse,
                context={"request_text": "Data Analyst, Bengaluru"},
            )
        except Exception as exc:  # noqa: BLE001 - this script reports, it does not raise
            print(f"\nMODEL PING FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
            print(f"model={settings.llm_model} (a retired model name returns 404 here)", file=sys.stderr)
            return 2
        print(f"\nmodel ping ok: {settings.llm_model} -> "
              f"role={parsed.request.role!r} location={parsed.request.location!r}")
        usage = getattr(deps.llm, "usage_summary", None)
        if callable(usage):
            print(f"tokens: {usage()}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
