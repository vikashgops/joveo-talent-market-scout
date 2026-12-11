"""Runtime settings, read once from the environment.

Everything tunable lives here so the graph nodes never read os.environ directly.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    # LLM
    llm_provider: str = "google"          # "google" | "stub"
    llm_model: str = "gemini-2.5-flash"
    google_api_key: str | None = None
    llm_temperature: float = 0.2
    llm_stub_reason: str | None = None    # set when a key was expected but missing

    # Jobs data
    adzuna_app_id: str | None = None
    adzuna_app_key: str | None = None
    jobs_provider: str = "auto"           # "auto" | "adzuna" | "remotive"
    default_country: str = "in"

    # Graph limits (all explained in the write-up)
    max_postings: int = 240
    min_postings_for_analysis: int = 12
    max_broaden_attempts: int = 2
    batch_size: int = 20
    results_per_page: int = 50
    http_timeout: float = 20.0
    http_attempts: int = 3

    # Pauses
    require_plan_approval: bool = True    # the second, optional pause

    # UI
    public_demo: bool = False             # hides the "custom request" form when true

    @classmethod
    def load(cls) -> "Settings":
        settings = cls(
            llm_provider=os.environ.get("LLM_PROVIDER", "google").strip().lower(),
            llm_model=os.environ.get("LLM_MODEL", "gemini-2.5-flash"),
            google_api_key=os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY"),
            adzuna_app_id=os.environ.get("ADZUNA_APP_ID"),
            adzuna_app_key=os.environ.get("ADZUNA_APP_KEY"),
            jobs_provider=os.environ.get("JOBS_PROVIDER", "auto").strip().lower(),
            default_country=os.environ.get("DEFAULT_COUNTRY", "in").strip().lower(),
            max_postings=_env_int("MAX_POSTINGS", 240),
            min_postings_for_analysis=_env_int("MIN_POSTINGS_FOR_ANALYSIS", 12),
            max_broaden_attempts=_env_int("MAX_BROADEN_ATTEMPTS", 2),
            batch_size=_env_int("BATCH_SIZE", 20),
            results_per_page=_env_int("RESULTS_PER_PAGE", 50),
            http_timeout=float(os.environ.get("HTTP_TIMEOUT", "20")),
            http_attempts=_env_int("HTTP_ATTEMPTS", 3),
            require_plan_approval=_env_bool("REQUIRE_PLAN_APPROVAL", True),
            public_demo=_env_bool("PUBLIC_DEMO", False),
        )
        # A missing key must not take the app down; it must be visible instead.
        if settings.llm_provider == "google" and not settings.google_api_key:
            object.__setattr__(settings, "llm_provider", "stub")
            object.__setattr__(settings, "llm_stub_reason",
                               "LLM_PROVIDER=google but GOOGLE_API_KEY is not set, so the deterministic stub is running")
        return settings

    @property
    def adzuna_configured(self) -> bool:
        return bool(self.adzuna_app_id and self.adzuna_app_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings.load()
