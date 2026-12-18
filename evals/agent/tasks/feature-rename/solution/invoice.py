"""The invoice sent to the customer."""
from totals import order_total


def invoice_text(customer, lines):
    total = order_total(lines)
    return f"Invoice for {customer}: {total / 100:.2f}"
