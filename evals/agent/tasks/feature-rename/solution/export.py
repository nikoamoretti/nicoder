"""Rows for the accounting export."""
from totals import order_total as total_of


def export_row(order_id, lines):
    # order_total gives cents; accounting wants cents too
    return {"order": order_id, "total_cents": total_of(lines), "lines": len(lines)}
