# Issue: Calendar interval merger drops nested spans, ignores unsorted input, and computes wrong free slots

Calendar availability bugs in `intervals.py`:
1. Unsorted intervals and adjacent touching intervals (e.g., `(1, 3)` and `(3, 5)`) are not merged properly.
2. Nested intervals (e.g., `(1, 10)` followed by `(2, 5)`) shrink the merged end time instead of preserving the outer end time.
3. `find_free_slots()` produces inverted or out-of-bounds free slots when busy intervals extend outside `[day_start, day_end]`.

Fix `intervals.py` so all tests in `test_intervals.py` pass without modifying the test suite.
