"""The orders export."""
from pathlib import Path


def export(records, out_dir, dry_run=False):
    """Write orders.txt, one line per record; returns its path."""
    path = Path(out_dir) / "orders.txt"
    lines = ["id;name"] + [str(r["id"]) + ";" + str(r["name"]) for r in records]
    if not dry_run:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
