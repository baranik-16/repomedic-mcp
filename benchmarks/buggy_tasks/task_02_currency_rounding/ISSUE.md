# Issue: Invoice totals suffer penny rounding drift and split bills lose cents

Customers report discrepancies in `billing.py`:
1. Half-cent values (e.g., `$1.005` or `$2.675`) round inconsistently instead of standard commercial half-up rounding (`ROUND_HALF_UP`).
2. Discounted invoices compute tax on the pre-discount subtotal or drift by a cent due to floating-point arithmetic.
3. `split_bill()` loses or duplicates pennies when splitting an amount that is not evenly divisible among participants.

Fix `billing.py` so all tests in `test_billing.py` pass without modifying the test suite.
