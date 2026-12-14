"""Cost routing: cheap model first, escalate only when the cheap answer fails."""
from __future__ import annotations

import pytest

from app.llm import ModelRouter


class FakeSchema:
    __name__ = "FakeSchema"


def test_a_good_cheap_answer_never_touches_the_expensive_model():
    calls: list[str] = []

    def call(model, schema, system, user):
        calls.append(model)
        return {"answer": "ok"}

    router = ModelRouter(call, cheap="lite", strong="full")
    parsed, model_used, escalated = router.run(schema=FakeSchema, system="s", user="u")

    assert parsed == {"answer": "ok"}
    assert model_used == "lite" and escalated is False
    assert calls == ["lite"]
    assert router.escalations == 0
    assert router.summary()["calls_by_model"] == {"lite": 1, "full": 0}


def test_a_failing_cheap_answer_escalates_once_and_is_recorded():
    calls: list[str] = []

    def call(model, schema, system, user):
        calls.append(model)
        if model == "lite":
            raise ValueError("validation failed")
        return {"answer": "ok"}

    router = ModelRouter(call, cheap="lite", strong="full")
    parsed, model_used, escalated = router.run(schema=FakeSchema, system="s", user="u")

    assert parsed == {"answer": "ok"}
    assert model_used == "full" and escalated is True
    assert calls == ["lite", "full"]
    summary = router.summary()
    assert summary["escalations"] == 1
    assert summary["calls_by_model"] == {"lite": 1, "full": 1}


def test_if_both_fail_the_error_surfaces():
    def call(model, schema, system, user):
        raise ValueError(f"{model} failed")

    router = ModelRouter(call, cheap="lite", strong="full")
    with pytest.raises(ValueError):
        router.run(schema=FakeSchema, system="s", user="u")
    assert router.escalations == 1


def test_the_same_model_on_both_sides_does_not_double_call():
    calls: list[str] = []

    def call(model, schema, system, user):
        calls.append(model)
        return {"answer": "ok"}

    router = ModelRouter(call, cheap="same", strong="same")
    _, model_used, escalated = router.run(schema=FakeSchema, system="s", user="u")
    assert calls == ["same"] and escalated is False and model_used == "same"


def test_a_rate_limit_is_waited_out_rather_than_failing_the_run():
    """A per-minute 429 should cost a couple of seconds, not a degraded brief."""
    from app.config import Settings
    from app.llm import GoogleLLM

    calls = {"n": 0}

    class Flaky:
        def invoke(self, messages):
            calls["n"] += 1
            if calls["n"] < 3:
                raise RuntimeError("429 Too Many Requests: quota exceeded")
            return "ok"

    llm = object.__new__(GoogleLLM)          # no client needed for the backoff itself
    llm.log = __import__("app.logging", fromlist=["get_logger"]).get_logger("test")
    assert llm._invoke_with_backoff(Flaky(), [], attempts=3) == "ok"
    assert calls["n"] == 3

    calls["n"] = 0

    class AlwaysBroken:
        def invoke(self, messages):
            calls["n"] += 1
            raise ValueError("bad schema")

    try:
        llm._invoke_with_backoff(AlwaysBroken(), [], attempts=3)
    except ValueError:
        pass
    assert calls["n"] == 1                   # a non-429 is raised at once, never retried
