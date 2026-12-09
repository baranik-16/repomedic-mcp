# Issue: Pagination offsets, page counts, and navigation flags are broken

Users report three problems in `paginate()`:
1. Requesting `page=1` skips the first page of results and returns page 2's items.
2. `total_pages` is undercounted when `len(items)` is not an exact multiple of `page_size` (and behaves unexpectedly for empty datasets).
3. `has_next` and `has_prev` flags are inaccurate on boundary pages, and invalid `page`/`page_size` inputs are not consistently validated.

Fix `paginator.py` so all tests in `test_paginator.py` pass without modifying the test suite.
