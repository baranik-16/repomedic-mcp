"""In-memory LRU Cache with optional per-entry TTL."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from typing import Any


class TTLLRUCache:
    """Least-Recently-Used cache with optional time-to-live (in seconds).

    - ``clock`` returns current time in seconds (injectable for deterministic testing).
    - ``get(key)`` returns the cached value (or ``default`` if absent/expired) and
      marks the key as most-recently-used.
    - ``put(key, value, ttl=None)`` inserts or updates ``key``, marking it as
      most-recently-used. Expired entries should be purged before evicting live
      entries when enforcing ``capacity``.
    - ``ttl`` overrides ``default_ttl`` when explicitly provided; ``ttl <= 0`` means
      the entry is immediately expired and should not remain cached.
    """

    def __init__(
        self,
        capacity: int,
        default_ttl: float | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if capacity < 1:
            raise ValueError("capacity must be >= 1")
        self.capacity = capacity
        self.default_ttl = default_ttl
        self._clock = clock or self._default_clock
        self._store: OrderedDict[str, tuple[Any, float | None]] = OrderedDict()

    @staticmethod
    def _default_clock() -> float:
        import time

        return time.monotonic()

    def _is_expired(self, expires_at: float | None, now: float) -> bool:
        return expires_at is not None and now > expires_at

    def get(self, key: str, default: Any = None) -> Any:
        if key not in self._store:
            return default
        value, expires_at = self._store[key]
        now = self._clock()
        if self._is_expired(expires_at, now):
            del self._store[key]
            return default
        return value

    def put(self, key: str, value: Any, ttl: float | None = None) -> None:
        now = self._clock()
        effective_ttl = self.default_ttl if ttl is None else ttl
        expires_at = None if effective_ttl is None else now + effective_ttl

        if len(self._store) >= self.capacity:
            self._store.popitem(last=False)

        self._store[key] = (value, expires_at)

    def keys(self) -> list[str]:
        """Return currently live (non-expired) keys in LRU -> MRU order."""
        now = self._clock()
        return [k for k, (_, exp) in self._store.items() if not self._is_expired(exp, now)]

    def __len__(self) -> int:
        return len(self.keys())
