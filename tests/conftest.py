import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from app.config import Settings
from app.deps import Deps


@pytest.fixture()
def settings() -> Settings:
    return Settings(llm_provider="stub", jobs_provider="fixture")


@pytest.fixture()
def deps(settings) -> Deps:
    return Deps.build(settings)
