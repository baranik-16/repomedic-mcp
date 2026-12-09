# Issue: Timezone conversion corrupts wall-clock times and meeting overlap checks fail across timezones

Scheduling bugs reported in `scheduler.py`:
1. Converting an aware meeting timestamp to another timezone alters the underlying instant instead of preserving the instant in the target timezone.
2. Comparing naive and timezone-aware datetimes raises `TypeError` instead of treating naive datetimes as UTC per module contract.
3. Back-to-back meetings (e.g., 10:00–11:00 and 11:00–12:00) are falsely flagged as conflicting, while cross-timezone conflicts are sometimes missed.

Fix `scheduler.py` so all tests in `test_scheduler.py` pass without modifying the test suite.
