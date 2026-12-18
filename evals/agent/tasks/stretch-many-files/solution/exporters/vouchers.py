"""The vouchers export."""
from pathlib import Path


def export(records, out_dir, dry_run=False):
    """Write vouchers.txt, one line per record; returns its path."""
    path = Path(out_dir) / "vouchers.txt"
    lines = ["name;qty;price"] + [str(r["name"]) + ";" + str(r["qty"]) + ";" + str(r["price"]) for r in records]
    if not dry_run:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
