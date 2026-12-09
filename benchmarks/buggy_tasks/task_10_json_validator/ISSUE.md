# Issue: JSON schema validator accepts booleans as integers, skips nested validation, and mishandles nullable/bounds

API payload validation bugs in `schema_validator.py`:
1. Boolean values (`True`/`False`) pass `"integer"` and `"number"` type checks instead of being rejected.
2. Nested `"object"` properties and `"array"` items are not recursively validated with full dotted/indexed error paths (e.g., `user.age`, `items[1].price`).
3. `"nullable": True` fields still fail type validation when the value is `None`, and length/numeric bounds have off-by-one checks.

Fix `schema_validator.py` so all tests in `test_schema_validator.py` pass without modifying the test suite.
