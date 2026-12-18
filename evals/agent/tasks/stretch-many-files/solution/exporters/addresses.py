"""The addresses export."""
from pathlib import Path


def export(records, out_dir, dry_run=False):
    """Write addresses.txt, one line per record; returns its path."""
    path = Path(out_dir) / "addresses.txt"
    lines = ["id;price"] + [str(r["id"]) + ";" + str(r["price"]) for r in records]
    if not dry_run:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
