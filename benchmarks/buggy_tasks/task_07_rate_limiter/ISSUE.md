# Issue: Sliding-window rate limiter starves clients after rejection and mishandles window expiry

API gateway tests uncovered multiple bugs in `rate_limiter.py`:
1. Requests arriving at the exact moment a previous request expires (`now - oldest == window_seconds`) are still rejected instead of allowed.
2. Rejected requests are counted against the client's window, causing persistent starvation even after the client pauses.
3. `remaining()` and `retry_after()` return incorrect values when the client is blocked or already has available quota.

Fix `rate_limiter.py` so all tests in `test_rate_limiter.py` pass without modifying the test suite.
