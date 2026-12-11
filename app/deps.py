"""Dependencies handed to every node factory.

Passing them explicitly (instead of reading globals) is what lets the tests run
the same graph with a stub model, a fixture provider and no network.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .config import Settings
from .llm import LLMClient
from .providers import JobProvider


@dataclass
class Deps:
    settings: Settings
    llm: LLMClient
    provider: JobProvider
    search_tool: Any

    @classmethod
    def build(cls, settings: Settings | None = None) -> "Deps":
        from .llm import get_llm
        from .providers import get_provider
        from .tools.jobs_api import build_search_jobs

        settings = settings or Settings.load()
        provider = get_provider(settings)
        return cls(
            settings=settings,
            llm=get_llm(settings),
            provider=provider,
            search_tool=build_search_jobs(provider, settings),
        )
