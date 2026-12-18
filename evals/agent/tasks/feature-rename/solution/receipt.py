"""The receipt printed at the till."""
import totals


def receipt_lines(lines):
    rows = [f"{quantity} x {name}" for name, _, quantity in lines]
    return rows + [f"TOTAL {totals.order_total(lines)}"]
