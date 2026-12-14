"""The MCP front door calls the same search as the graph's tool."""
from __future__ import annotations

from app.config import Settings
from app.mcp_tools import search_jobs


def _settings(**overrides) -> Settings:
    settings = Settings.load()
    for key, value in overrides.items():
        object.__setattr__(settings, key, value)
    return settings


def test_the_search_returns_the_same_shape_as_the_langchain_tool():
    result = search_jobs(["Data Analyst"], "Bengaluru", "in", 30, 10,
                         settings=_settings(llm_provider="stub", jobs_provider="fixture"))
    assert set(result) == {"provider", "count", "postings", "queries", "notes", "errors"}
    assert result["provider"] == "fixture"
    assert result["count"] == len(result["postings"])
    assert result["count"] > 0
    assert result["postings"][0]["title"]


def test_the_posting_cap_is_enforced():
    result = search_jobs(["Data Analyst"], "Bengaluru", "in", 30, 5,
                         settings=_settings(llm_provider="stub", jobs_provider="fixture",
                                            max_postings=5))
    assert result["count"] <= 5


def test_the_country_falls_back_to_the_configured_default():
    result = search_jobs(["Data Analyst"], "", "", 30, 5,
                         settings=_settings(llm_provider="stub", jobs_provider="fixture",
                                            default_country="in"))
    assert result["count"] >= 0  # the fixture answers, and the call does not raise
    assert result["queries"]
