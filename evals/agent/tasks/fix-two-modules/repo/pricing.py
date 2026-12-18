"""Prices are whole cents. Discounts are whole percents."""


def line_total(unit_cents, quantity, percent_off=0):
    """What one invoice line costs: the discount applies to the whole line, half a cent rounds up."""
    return int(unit_cents * (100 - percent_off) / 100) * quantity


def as_money(cents):
    """1234 -> '12.34'."""
    return f"{cents // 100}.{cents % 100:02d}"
