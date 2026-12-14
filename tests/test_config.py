"""Configuration validation: a bad environment fails at startup, with the variable named."""
from __future__ import annotations

import pytest

from app.config import ConfigError, DEFAULT_LLM_MODEL, Settings


def _clean(monkeypatch, **env):
    for name in ("LLM_PROVIDER", "LLM_MODEL", "GOOGLE_API_KEY", "GEMINI_API_KEY", "JOBS_PROVIDER",
                 "ADZUNA_APP_ID", "ADZUNA_APP_KEY", "DEFAULT_COUNTRY", "MAX_POSTINGS",
                 "MIN_POSTINGS_FOR_ANALYSIS", "BATCH_SIZE", "RESULTS_PER_PAGE", "LOG_FORMAT",
                 "LOG_LEVEL", "LLM_TIMEOUT", "LLM_MAX_RETRIES", "LLM_TEMPERATURE",
                 "REQUIRE_PLAN_APPROVAL", "PUBLIC_DEMO"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)


def test_defaults_are_usable_without_any_environment(monkeypatch):
    _clean(monkeypatch)
    settings = Settings.load()
    assert settings.llm_model == DEFAULT_LLM_MODEL
    assert settings.batch_size == 20
    # No key: the app still runs, and says why the stub is in place.
    assert settings.llm_provider == "stub"
    assert "GOOGLE_API_KEY" in (settings.llm_stub_reason or "")


def test_a_malformed_number_names_the_variable(monkeypatch):
    _clean(monkeypatch, BATCH_SIZE="lots")
    with pytest.raises(ConfigError) as excinfo:
        Settings.load()
    assert "BATCH_SIZE" in str(excinfo.value)
    assert "lots" in str(excinfo.value)


def test_an_out_of_range_number_names_the_limit(monkeypatch):
    _clean(monkeypatch, RESULTS_PER_PAGE="500")
    with pytest.raises(ConfigError) as excinfo:
        Settings.load()
    assert "RESULTS_PER_PAGE" in str(excinfo.value)
    assert "50" in str(excinfo.value)


def test_an_unknown_provider_lists_the_choices(monkeypatch):
    _clean(monkeypatch, LLM_PROVIDER="openai")
    with pytest.raises(ConfigError) as excinfo:
        Settings.load()
    assert "LLM_PROVIDER" in str(excinfo.value)
    assert "google" in str(excinfo.value)


def test_asking_for_adzuna_without_keys_fails_at_startup(monkeypatch):
    _clean(monkeypatch, JOBS_PROVIDER="adzuna")
    with pytest.raises(ConfigError) as excinfo:
        Settings.load()
    message = str(excinfo.value)
    assert "ADZUNA_APP_ID" in message and "JOBS_PROVIDER=auto" in message


def test_auto_without_adzuna_keys_is_allowed(monkeypatch):
    _clean(monkeypatch, JOBS_PROVIDER="auto")
    settings = Settings.load()
    assert settings.jobs_provider == "auto"
    assert settings.adzuna_configured is False


def test_contradictory_limits_are_rejected(monkeypatch):
    _clean(monkeypatch, MIN_POSTINGS_FOR_ANALYSIS="300", MAX_POSTINGS="100")
    with pytest.raises(ConfigError) as excinfo:
        Settings.load()
    assert "MIN_POSTINGS_FOR_ANALYSIS" in str(excinfo.value)


def test_a_bad_country_code_is_rejected(monkeypatch):
    _clean(monkeypatch, DEFAULT_COUNTRY="india")
    with pytest.raises(ConfigError) as excinfo:
        Settings.load()
    assert "DEFAULT_COUNTRY" in str(excinfo.value)


def test_log_level_is_case_insensitive_and_canonical(monkeypatch):
    _clean(monkeypatch, LOG_LEVEL="warning", LOG_FORMAT="TEXT")
    settings = Settings.load()
    assert settings.log_level == "WARNING"
    assert settings.log_format == "text"


def test_an_unknown_log_level_is_rejected(monkeypatch):
    _clean(monkeypatch, LOG_LEVEL="chatty")
    with pytest.raises(ConfigError) as excinfo:
        Settings.load()
    assert "LOG_LEVEL" in str(excinfo.value)


def test_cost_routing_is_off_by_default_and_reported(monkeypatch):
    _clean(monkeypatch)
    assert Settings.load().cost_routing is False
    _clean(monkeypatch, COST_ROUTING="true", LLM_CHEAP_MODEL="gemini-3.5-flash-lite")
    described = Settings.load().describe()
    assert described["cost_routing"] is True
    assert described["llm_cheap_model"] == "gemini-3.5-flash-lite"


def test_a_key_switches_the_model_on(monkeypatch):
    _clean(monkeypatch, LLM_PROVIDER="google", GOOGLE_API_KEY="test-key")
    settings = Settings.load()
    assert settings.llm_provider == "google"
    assert settings.llm_stub_reason is None


def test_stub_provider_says_so(monkeypatch):
    _clean(monkeypatch, LLM_PROVIDER="stub")
    settings = Settings.load()
    assert settings.llm_provider == "stub"
    assert "LLM_PROVIDER=stub" in (settings.llm_stub_reason or "")


def test_describe_never_leaks_a_secret(monkeypatch):
    _clean(monkeypatch, GOOGLE_API_KEY="secret-key-value", ADZUNA_APP_ID="app-id",
           ADZUNA_APP_KEY="app-key")
    described = Settings.load().describe()
    blob = str(described)
    assert "secret-key-value" not in blob
    assert "app-key" not in blob
    assert described["google_api_key_set"] is True
    assert described["adzuna_keys_set"] is True
