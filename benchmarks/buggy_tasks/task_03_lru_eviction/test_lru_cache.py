"""Unit tests for lru_cache.py."""

import pytest
from lru_cache import TTLLRUCache


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_get_refreshes_recency():
    clock = FakeClock()
    cache = TTLLRUCache(capacity=2, clock=clock)
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1  # 'a' is now MRU, 'b' is LRU
    cache.put("c", 3)  # should evict 'b', keeping 'a' and 'c'
    assert cache.get("b") is None
    assert cache.get("a") == 1
    assert cache.get("c") == 3


def test_update_existing_key_at_capacity_does_not_evict():
    clock = FakeClock()
    cache = TTLLRUCache(capacity=2, clock=clock)
    cache.put("a", 1)
    cache.put("b", 2)
    cache.put("a", 10)  # update 'a' in place and mark MRU
    assert len(cache) == 2
    assert cache.keys() == ["b", "a"]
    cache.put("c", 3)  # should evict 'b', not 'a'
    assert cache.get("a") == 10
    assert cache.get("b") is None
    assert cache.get("c") == 3


def test_expired_entries_purged_before_live_eviction():
    clock = FakeClock()
    cache = TTLLRUCache(capacity=2, clock=clock)
    cache.put("short", "old", ttl=5.0)
    cache.put("long", "keep", ttl=50.0)
    clock.advance(5.0)  # 'short' expires exactly at t=105.0
    cache.put("new", "fresh", ttl=50.0)
    assert cache.get("short") is None
    assert cache.get("long") == "keep"
    assert cache.get("new") == "fresh"
    assert len(cache) == 2


def test_non_positive_ttl_not_stored_and_clears_existing():
    clock = FakeClock()
    cache = TTLLRUCache(capacity=2, clock=clock)
    cache.put("a", 1, ttl=10.0)
    cache.put("a", 2, ttl=0.0)
    assert cache.get("a") is None
    assert len(cache) == 0


def test_default_ttl_and_invalid_capacity():
    clock = FakeClock()
    cache = TTLLRUCache(capacity=2, default_ttl=10.0, clock=clock)
    cache.put("x", 42)
    clock.advance(9.9)
    assert cache.get("x") == 42
    clock.advance(0.1)
    assert cache.get("x") is None

    with pytest.raises(ValueError):
        TTLLRUCache(capacity=0)
