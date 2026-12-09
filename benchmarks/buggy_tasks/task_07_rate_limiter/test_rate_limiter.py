"""Unit tests for rate_limiter.py."""

import pytest
from rate_limiter import SlidingWindowRateLimiter


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_allows_up_to_limit_then_blocks():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(max_requests=3, window_seconds=10.0, clock=clock)

    assert limiter.allow("u1") is True
    assert limiter.allow("u1") is True
    assert limiter.allow("u1") is True
    assert limiter.remaining("u1") == 0
    assert limiter.allow("u1") is False


def test_rejected_requests_do_not_consume_quota():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=10.0, clock=clock)

    assert limiter.allow("u1") is True
    clock.advance(2.0)
    assert limiter.allow("u1") is True
    clock.advance(3.0)
    # Blocked burst at t=1005 must NOT pollute history
    assert limiter.allow("u1") is False
    assert limiter.allow("u1") is False
    assert limiter.remaining("u1") == 0

    # At t=1010.0 the first request (t=1000.0) expires cleanly
    clock.advance(5.0)
    assert limiter.remaining("u1") == 1
    assert limiter.allow("u1") is True


def test_exact_window_boundary_expiry():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(max_requests=1, window_seconds=5.0, clock=clock)
    assert limiter.allow("c") is True
    clock.advance(5.0)
    assert limiter.allow("c") is True


def test_retry_after_uses_oldest_active_request():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=10.0, clock=clock)
    assert limiter.retry_after("u1") == 0.0
    limiter.allow("u1")  # t=1000
    clock.advance(4.0)
    limiter.allow("u1")  # t=1004
    clock.advance(1.0)  # t=1005 -> oldest expires at 1010 -> wait 5.0s
    assert limiter.retry_after("u1") == pytest.approx(5.0)


def test_clients_are_isolated_and_invalid_config_raises():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(max_requests=1, window_seconds=10.0, clock=clock)
    assert limiter.allow("alice") is True
    assert limiter.allow("bob") is True
    assert limiter.allow("alice") is False

    with pytest.raises(ValueError):
        SlidingWindowRateLimiter(max_requests=0, window_seconds=10.0)
    with pytest.raises(ValueError):
        SlidingWindowRateLimiter(max_requests=1, window_seconds=0.0)
