"""Rows for the accounting export."""
from totals import calc_total as total_of


def export_row(order_id, lines):
    # calc_total gives cents; accounting wants cents too
    return {"order": order_id, "total_cents": total_of(lines), "lines": len(lines)}
