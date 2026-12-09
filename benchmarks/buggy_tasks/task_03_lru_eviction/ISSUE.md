# Issue: LRU cache evicts active keys, mishandles updates at capacity, and leaks expired entries

Production monitoring surfaced several defects in `lru_cache.py`:
1. Recently read keys are still evicted before older untouched keys.
2. Updating an existing key when the cache is at full capacity evicts an unrelated entry instead of overwriting in place.
3. Entries past their TTL are sometimes returned or take up capacity that prevents fresh inserts from staying cached without evicting live keys.

Fix `lru_cache.py` so all tests in `test_lru_cache.py` pass without modifying the test suite.
