"""Unit tests for billing.py."""

from decimal import Decimal

import pytest
from billing import LineItem, calculate_invoice, split_bill


def test_commercial_half_up_rounding():
    items = [LineItem("Widget", "1.005", 1)]
    summary = calculate_invoice(items, tax_rate="0.00", discount_rate="0.00")
    assert summary.subtotal == Decimal("1.01")
    assert summary.total == Decimal("1.01")


def test_floating_point_classic_drift_and_tax_after_discount():
    items = [
        LineItem("Pen", "0.10", 1),
        LineItem("Pencil", "0.20", 1),
        LineItem("Notebook", "9.70", 1),
    ]
    summary = calculate_invoice(items, tax_rate="0.0825", discount_rate="0.10")
    assert summary.subtotal == Decimal("10.00")
    assert summary.discount == Decimal("1.00")
    # 9.00 * 0.0825 = 0.7425 -> 0.74
    assert summary.tax == Decimal("0.74")
    assert summary.total == Decimal("9.74")


def test_half_cent_tax_rounds_half_up_not_bankers():
    # Subtotal 10.00, 0.0055 tax = 0.055 -> ROUND_HALF_UP => 0.06 (banker's would give 0.06,
    # try 2.50 * 0.01 = 0.025 -> ROUND_HALF_UP => 0.03 whereas round() gives 0.02!)
    items = [LineItem("Coffee", "2.50", 1)]
    summary = calculate_invoice(items, tax_rate="0.01", discount_rate="0.00")
    assert summary.subtotal == Decimal("2.50")
    assert summary.tax == Decimal("0.03")
    assert summary.total == Decimal("2.53")


def test_split_bill_distributes_remainder_cents():
    shares = split_bill("100.00", 3)
    assert shares == [Decimal("33.34"), Decimal("33.33"), Decimal("33.33")]
    assert sum(shares) == Decimal("100.00")

    shares2 = split_bill("0.05", 3)
    assert shares2 == [Decimal("0.02"), Decimal("0.02"), Decimal("0.01")]
    assert sum(shares2) == Decimal("0.05")


def test_split_bill_exact_and_zero():
    assert split_bill("0.00", 4) == [Decimal("0.00")] * 4
    assert split_bill("20.00", 4) == [Decimal("5.00")] * 4


def test_invalid_inputs():
    with pytest.raises(ValueError):
        calculate_invoice([LineItem("Bad", "-1.00", 1)])
    with pytest.raises(ValueError):
        calculate_invoice([LineItem("Bad", "1.00", 1)], tax_rate="1.5")
    with pytest.raises(ValueError):
        split_bill("10.00", 0)
    with pytest.raises(ValueError):
        split_bill("-5.00", 2)
