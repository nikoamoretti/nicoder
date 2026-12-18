"""The invoice sent to the customer."""
from totals import calc_total


def invoice_text(customer, lines):
    total = calc_total(lines)
    return f"Invoice for {customer}: {total / 100:.2f}"
