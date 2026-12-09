"""Per-client sliding-window rate limiter."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable


class SlidingWindowRateLimiter:
    """Allows at most ``max_requests`` in any sliding ``window_seconds`` interval.

    Boundary rule:
    - A request recorded at time ``t0`` occupies the half-open window
      ``[t0, t0 + window_seconds)``. At ``now >= t0 + window_seconds`` it has expired.
    - Rejected requests must NOT consume quota or extend the window.
    - ``retry_after(client_id)`` returns ``0.0`` if a request would currently be allowed,
      otherwise the exact positive number of seconds until the oldest active request expires.
    """

    def __init__(
        self,
        max_requests: int,
        window_seconds: float,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be >= 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._clock = clock or self._default_clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    @staticmethod
    def _default_clock() -> float:
        import time

        return time.monotonic()

    def _prune(self, client_id: str, now: float) -> deque[float]:
        q = self._hits[client_id]
        cutoff = now - self.window_seconds
        while q and q[0] < cutoff:
            q.popleft()
        return q

    def allow(self, client_id: str) -> bool:
        """Record and allow a request if under the limit; otherwise return False."""
        now = self._clock()
        q = self._prune(client_id, now)
        q.append(now)
        return len(q) <= self.max_requests

    def remaining(self, client_id: str) -> int:
        """Return how many more requests ``client_id`` can make right now."""
        now = self._clock()
        q = self._prune(client_id, now)
        return self.max_requests - len(q)

    def retry_after(self, client_id: str) -> float:
        """Return seconds until next allowed request, or 0.0 if currently allowed."""
        now = self._clock()
        q = self._prune(client_id, now)
        if len(q) < self.max_requests:
            return 0.0
        return (q[-1] + self.window_seconds) - now
