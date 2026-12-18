"""The invoice as text."""
from cart import totals
from pricing import as_money


def render(lines):
    """One row per line, then the total."""
    rows, total = totals(lines)
    out = [f"{name:<20}{as_money(cents):>10}" for name, cents in rows]
    out.append(f"{'TOTAL':<20}{as_money(total):>10}")
    return "\n".join(out)
