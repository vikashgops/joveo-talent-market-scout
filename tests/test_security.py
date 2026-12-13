"""Access control: the shared secret, the rate limit and the concurrency ceiling."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.security import ConcurrencyGate, RateLimiter, guard, provided_token, token_ok


class FakeRequest:
    def __init__(self, token: str | None = None, ip: str = "203.0.113.9") -> None:
        self.headers = {"x-demo-token": token} if token else {}
        self.query_params: dict[str, str] = {}
        self.client = type("Client", (), {"host": ip})()


def test_no_configured_token_means_no_gate():
    assert token_ok(None, None) is True
    assert token_ok(None, "anything") is True


def test_a_configured_token_must_match_exactly():
    assert token_ok("s3cret", "s3cret") is True
    assert token_ok("s3cret", "s3creT") is False
    assert token_ok("s3cret", None) is False
    assert token_ok("s3cret", "") is False


def test_the_token_can_arrive_in_the_header_or_the_query():
    assert provided_token(FakeRequest(token="abc")) == "abc"
    query_request = FakeRequest()
    query_request.query_params = {"k": "xyz"}
    assert provided_token(query_request) == "xyz"


def test_guard_rejects_a_missing_or_wrong_token():
    limiter = RateLimiter(per_minute=100)
    with pytest.raises(HTTPException) as missing:
        guard(FakeRequest(), expected_token="s3cret", limiter=limiter)
    assert missing.value.status_code == 401
    with pytest.raises(HTTPException) as wrong:
        guard(FakeRequest(token="nope"), expected_token="s3cret", limiter=limiter)
    assert wrong.value.status_code == 401
    guard(FakeRequest(token="s3cret"), expected_token="s3cret", limiter=limiter)


def test_guard_allows_everything_when_no_token_is_configured():
    guard(FakeRequest(), expected_token=None, limiter=RateLimiter(per_minute=1))


def test_the_rate_limit_window_closes_after_the_budget():
    limiter = RateLimiter(per_minute=2)
    assert limiter.allow("1.2.3.4") == (True, 0)
    assert limiter.allow("1.2.3.4") == (True, 0)
    allowed, retry_after = limiter.allow("1.2.3.4")
    assert allowed is False and retry_after >= 1
    assert limiter.allow("5.6.7.8")[0] is True, "one noisy caller must not block another"


def test_guard_turns_the_rate_limit_into_429():
    limiter = RateLimiter(per_minute=1)
    guard(FakeRequest(), expected_token=None, limiter=limiter)
    with pytest.raises(HTTPException) as excinfo:
        guard(FakeRequest(), expected_token=None, limiter=limiter)
    assert excinfo.value.status_code == 429
    assert excinfo.value.headers["Retry-After"]


def test_zero_disables_the_rate_limit():
    limiter = RateLimiter(per_minute=0)
    for _ in range(50):
        assert limiter.allow("1.1.1.1")[0] is True


def test_the_concurrency_ceiling_holds_and_releases():
    gate = ConcurrencyGate(limit=2)
    assert gate.acquire() and gate.acquire()
    assert gate.acquire() is False
    assert gate.active == 2
    gate.release()
    assert gate.acquire() is True
