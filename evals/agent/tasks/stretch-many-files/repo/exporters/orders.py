"""The orders export."""
from pathlib import Path


def export(records, out_dir):
    """Write orders.txt, one line per record; returns its path."""
    path = Path(out_dir) / "orders.txt"
    lines = ["id;name"] + [str(r["id"]) + ";" + str(r["name"]) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
