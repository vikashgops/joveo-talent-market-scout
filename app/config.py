"""Runtime settings, read once from the environment.

Everything tunable lives here so the graph nodes never read os.environ directly.

Two rules this module enforces:

- A malformed value is a startup failure with a readable message, never a silent
  default. ``BATCH_SIZE=lots`` stops the app with ``BATCH_SIZE must be an integer``
  instead of quietly running with 20 and looking fine.
- A missing key is not a startup failure. The app runs, but every surface says
  which capability is missing (``llm_stub_reason``, ``provider_status``, the header
  badges and the run notes). The one exception is asking for a provider you have
  no credentials for: ``JOBS_PROVIDER=adzuna`` with no Adzuna keys is a
  configuration mistake, so it fails at startup rather than producing empty runs.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

#: Models that answer structured-output and tool-calling requests today.
#: ``gemini-2.5-flash`` is retired for new API keys (it returns 404 "no longer
#: available to new users"), so it must not be the default. See HANDOFF.md.
# gemini-3.5-flash accepted the key but never answered a generateContent request
# (three attempts, 45s each, zero bytes); gemini-3.5-flash-lite answers in a second.
DEFAULT_LLM_MODEL = "gemini-3.5-flash-lite"

LLM_PROVIDERS = ("google", "stub")
JOBS_PROVIDERS = ("auto", "adzuna", "remotive", "fixture")
LOG_FORMATS = ("json", "text")
STORES = ("memory", "sqlite")
RETRIEVERS = ("bm25", "embeddings", "pgvector")
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


class ConfigError(RuntimeError):
    """A bad or contradictory environment variable.

    Raised at import time so the failure lands before the app serves a request.
    The message names the variable, the value it saw, and what would be accepted.
    """


def _env(name: str) -> str | None:
    raw = os.environ.get(name)
    if raw is None:
        return None
    raw = raw.strip()
    return raw or None


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    lowered = raw.lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{name} must be a boolean (true/false), got {raw!r}")


def _env_int(name: str, default: int, *, minimum: int | None = None,
             maximum: int | None = None) -> int:
    raw = _env(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from None
    if minimum is not None and value < minimum:
        raise ConfigError(f"{name} must be at least {minimum}, got {value}")
    if maximum is not None and value > maximum:
        raise ConfigError(f"{name} must be at most {maximum}, got {value}")
    return value


def _env_float(name: str, default: float, *, minimum: float | None = None,
               maximum: float | None = None) -> float:
    raw = _env(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from None
    if minimum is not None and value < minimum:
        raise ConfigError(f"{name} must be at least {minimum}, got {value}")
    if maximum is not None and value > maximum:
        raise ConfigError(f"{name} must be at most {maximum}, got {value}")
    return value


def _env_choice(name: str, default: str, choices: tuple[str, ...]) -> str:
    raw = _env(name)
    if raw is None:
        return default
    lowered = raw.lower()
    for choice in choices:
        if choice.lower() == lowered:
            return choice          # the canonical spelling, so INFO stays INFO
    raise ConfigError(f"{name} must be one of {', '.join(choices)}, got {raw!r}")


@dataclass(frozen=True)
class Settings:
    # LLM
    llm_provider: str = "google"          # "google" | "stub"
    llm_model: str = DEFAULT_LLM_MODEL
    google_api_key: str | None = None
    llm_temperature: float = 0.2
    llm_timeout: float = 60.0             # seconds per request, before the node falls back
    llm_max_retries: int = 2              # transport-level retries inside the client
    llm_stub_reason: str | None = None    # set when a key was expected but missing
    cost_routing: bool = False            # cheap model first, escalate on a validation failure
    llm_cheap_model: str = "gemini-3.5-flash-lite"

    # Jobs data
    adzuna_app_id: str | None = None
    adzuna_app_key: str | None = None
    jobs_provider: str = "auto"           # "auto" | "adzuna" | "remotive" | "fixture"
    default_country: str = "in"

    # Graph limits (all explained in the write-up)
    max_postings: int = 240
    min_postings_for_analysis: int = 12
    max_broaden_attempts: int = 2
    batch_size: int = 20
    results_per_page: int = 50
    fetch_concurrency: int = 4            # parallel job-board calls; a free key tolerates a few
    brief_cache_ttl_seconds: int = 600    # identical repeat search inside this window is instant
    http_timeout: float = 20.0
    http_attempts: int = 3

    # Pauses
    require_plan_approval: bool = True    # the second, optional pause

    # UI
    public_demo: bool = False             # hides the "custom request" form when true

    # Observability
    log_format: str = "json"              # "json" | "text"
    log_level: str = "INFO"

    # Access control for a shared demo
    demo_access_token: str | None = None  # unset = no gate (local dev, tests)
    rate_limit_per_minute: int = 20       # 0 disables the per-IP window
    max_concurrent_runs: int = 3          # 0 disables the ceiling

    # Retrieval over the postings corpus
    retriever: str = "bm25"               # "bm25" (keyless) | "embeddings" (needs a key)
    retrieval_top_k: int = 6
    retrieval_chunk_chars: int = 900
    pgvector_dsn: str | None = None       # needed only by RETRIEVER=pgvector
    embeddings_model: str = "text-embedding-004"

    # Persistence
    run_store: str = "memory"             # "memory" | "sqlite"
    run_store_path: str = "runs.db"
    checkpoint_backend: str = "memory"    # "memory" | "sqlite"
    checkpoint_path: str = "checkpoints.db"

    @classmethod
    def load(cls) -> "Settings":
        settings = cls(
            llm_provider=_env_choice("LLM_PROVIDER", "google", LLM_PROVIDERS),
            llm_model=_env("LLM_MODEL") or DEFAULT_LLM_MODEL,
            google_api_key=_env("GOOGLE_API_KEY") or _env("GEMINI_API_KEY"),
            llm_temperature=_env_float("LLM_TEMPERATURE", 0.2, minimum=0.0, maximum=2.0),
            llm_timeout=_env_float("LLM_TIMEOUT", 60.0, minimum=5.0, maximum=600.0),
            llm_max_retries=_env_int("LLM_MAX_RETRIES", 2, minimum=0, maximum=10),
            cost_routing=_env_bool("COST_ROUTING", False),
            llm_cheap_model=_env("LLM_CHEAP_MODEL") or "gemini-3.5-flash-lite",
            adzuna_app_id=_env("ADZUNA_APP_ID"),
            adzuna_app_key=_env("ADZUNA_APP_KEY"),
            jobs_provider=_env_choice("JOBS_PROVIDER", "auto", JOBS_PROVIDERS),
            default_country=(_env("DEFAULT_COUNTRY") or "in").lower(),
            max_postings=_env_int("MAX_POSTINGS", 240, minimum=5, maximum=1000),
            min_postings_for_analysis=_env_int("MIN_POSTINGS_FOR_ANALYSIS", 12, minimum=1, maximum=500),
            max_broaden_attempts=_env_int("MAX_BROADEN_ATTEMPTS", 2, minimum=0, maximum=5),
            batch_size=_env_int("BATCH_SIZE", 20, minimum=1, maximum=60),
            fetch_concurrency=_env_int("FETCH_CONCURRENCY", 4, minimum=1, maximum=8),
            brief_cache_ttl_seconds=_env_int("BRIEF_CACHE_TTL_SECONDS", 600, minimum=0, maximum=3600),
            results_per_page=_env_int("RESULTS_PER_PAGE", 50, minimum=1, maximum=50),
            http_timeout=_env_float("HTTP_TIMEOUT", 20.0, minimum=1.0, maximum=120.0),
            http_attempts=_env_int("HTTP_ATTEMPTS", 3, minimum=1, maximum=10),
            require_plan_approval=_env_bool("REQUIRE_PLAN_APPROVAL", True),
            public_demo=_env_bool("PUBLIC_DEMO", False),
            log_format=_env_choice("LOG_FORMAT", "json", LOG_FORMATS),
            log_level=_env_choice("LOG_LEVEL", "INFO", LOG_LEVELS),
            demo_access_token=_env("DEMO_ACCESS_TOKEN"),
            rate_limit_per_minute=_env_int("RATE_LIMIT_PER_MINUTE", 20, minimum=0, maximum=600),
            max_concurrent_runs=_env_int("MAX_CONCURRENT_RUNS", 3, minimum=0, maximum=50),
            retriever=_env_choice("RETRIEVER", "bm25", RETRIEVERS),
            retrieval_top_k=_env_int("RETRIEVAL_TOP_K", 6, minimum=1, maximum=20),
            retrieval_chunk_chars=_env_int("RETRIEVAL_CHUNK_CHARS", 900, minimum=200, maximum=4000),
            pgvector_dsn=_env("PGVECTOR_DSN"),
            embeddings_model=_env("EMBEDDINGS_MODEL") or "text-embedding-004",
            run_store=_env_choice("RUN_STORE", "memory", STORES),
            run_store_path=_env("RUN_STORE_PATH") or "runs.db",
            checkpoint_backend=_env_choice("CHECKPOINT_BACKEND", "memory", STORES),
            checkpoint_path=_env("CHECKPOINT_PATH") or "checkpoints.db",
        )
        settings._validate()
        return settings

    def _validate(self) -> None:
        if len(self.default_country) != 2 or not self.default_country.isalpha():
            raise ConfigError(
                f"DEFAULT_COUNTRY must be a two-letter country code (in, us, gb ...), "
                f"got {self.default_country!r}")
        if self.jobs_provider == "adzuna" and not self.adzuna_configured:
            raise ConfigError(
                "JOBS_PROVIDER=adzuna but ADZUNA_APP_ID and ADZUNA_APP_KEY are not both set. "
                "Either add both keys (https://developer.adzuna.com/signup) or use "
                "JOBS_PROVIDER=auto (Adzuna when keys exist, else the offline fixture).")
        if self.min_postings_for_analysis > self.max_postings:
            raise ConfigError(
                f"MIN_POSTINGS_FOR_ANALYSIS ({self.min_postings_for_analysis}) is larger than "
                f"MAX_POSTINGS ({self.max_postings}); no run could ever satisfy both")
        if self.batch_size > self.max_postings:
            raise ConfigError(
                f"BATCH_SIZE ({self.batch_size}) is larger than MAX_POSTINGS ({self.max_postings})")

        # A missing key must not take the app down; it must be visible instead.
        if self.llm_provider == "stub":
            object.__setattr__(self, "llm_stub_reason", "LLM_PROVIDER=stub, so the deterministic stub is running")
        elif not self.google_api_key:
            object.__setattr__(self, "llm_provider", "stub")
            object.__setattr__(self, "llm_stub_reason",
                               "LLM_PROVIDER=google but GOOGLE_API_KEY is not set, so the deterministic stub is running")

    @property
    def adzuna_configured(self) -> bool:
        return bool(self.adzuna_app_id and self.adzuna_app_key)

    def describe(self) -> dict[str, object]:
        """A log-safe summary: shapes and flags, never secret values."""
        return {
            "llm_provider": self.llm_provider,
            "llm_model": self.llm_model,
            "llm_stub_reason": self.llm_stub_reason,
            "cost_routing": self.cost_routing,
            "llm_cheap_model": self.llm_cheap_model if self.cost_routing else None,
            "google_api_key_set": bool(self.google_api_key),
            "jobs_provider": self.jobs_provider,
            "adzuna_keys_set": self.adzuna_configured,
            "batch_size": self.batch_size,
            "fetch_concurrency": self.fetch_concurrency,
            "brief_cache_ttl_seconds": self.brief_cache_ttl_seconds,
            "max_postings": self.max_postings,
            "min_postings_for_analysis": self.min_postings_for_analysis,
            "require_plan_approval": self.require_plan_approval,
            "default_country": self.default_country,
            "public_demo": self.public_demo,
            "log_format": self.log_format,
            "log_level": self.log_level,
            "auth_enabled": bool(self.demo_access_token),
            "rate_limit_per_minute": self.rate_limit_per_minute,
            "max_concurrent_runs": self.max_concurrent_runs,
            "run_store": self.run_store,
            "checkpoint_backend": self.checkpoint_backend,
            "retriever": self.retriever,
            "retrieval_top_k": self.retrieval_top_k,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings.load()
