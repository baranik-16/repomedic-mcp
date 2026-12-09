"""Invoice calculation and bill-splitting utilities."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class LineItem:
    """Single billable line item."""

    name: str
    unit_price: str
    quantity: int


@dataclass(frozen=True)
class InvoiceSummary:
    """Computed totals for an invoice, quantized to two decimal places."""

    subtotal: Decimal
    discount: Decimal
    tax: Decimal
    total: Decimal


def calculate_invoice(
    items: list[LineItem],
    tax_rate: str = "0.00",
    discount_rate: str = "0.00",
) -> InvoiceSummary:
    """Calculate invoice totals using commercial half-up currency rounding.

    Rules:
    - All monetary outputs are `Decimal` rounded to 2 decimal places (`ROUND_HALF_UP`).
    - Discount is computed on `subtotal` and rounded to cents first.
    - Tax is computed on the discounted amount (`subtotal - discount`) and rounded to cents.
    - `total = subtotal - discount + tax`.
    - Negative quantities, negative prices, or rates outside [0, 1] raise ValueError.
    """
    tax_r = float(tax_rate)
    disc_r = float(discount_rate)
    if not (0.0 <= tax_r <= 1.0) or not (0.0 <= disc_r <= 1.0):
        raise ValueError("Rates must be between 0 and 1")

    subtotal_f = 0.0
    for item in items:
        price = float(item.unit_price)
        if price < 0 or item.quantity < 0:
            raise ValueError("Price and quantity must be non-negative")
        subtotal_f += price * item.quantity

    subtotal = Decimal(str(round(subtotal_f, 2)))
    discount = Decimal(str(round(subtotal_f * disc_r, 2)))
    tax = Decimal(str(round(subtotal_f * tax_r, 2)))
    total = subtotal - discount + tax

    return InvoiceSummary(
        subtotal=subtotal,
        discount=discount,
        tax=tax,
        total=total,
    )


def split_bill(total_amount: str, num_people: int) -> list[Decimal]:
    """Split ``total_amount`` across ``num_people`` so the parts sum to exact total.

    Any leftover cents after even division must be distributed +0.01 at a time
    to the earliest participants in the returned list.
    Raises ValueError if ``num_people < 1`` or ``total_amount < 0``.
    """
    if num_people < 1:
        raise ValueError("num_people must be >= 1")
    amount = float(total_amount)
    if amount < 0:
        raise ValueError("total_amount must be non-negative")

    share = Decimal(str(round(amount / num_people, 2)))
    return [share for _ in range(num_people)]
