"""A cart is a list of lines: (name, unit price in cents, quantity, percent off)."""
from pricing import line_total


def totals(lines):
    """[(name, line total in cents)] plus the sum."""
    rows = [(name, line_total(unit, quantity, off)) for name, unit, quantity, off in lines]
    return rows, sum(total for _, total in rows)
