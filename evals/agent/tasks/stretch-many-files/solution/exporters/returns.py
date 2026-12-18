"""The returns export."""
from pathlib import Path


def export(records, out_dir, dry_run=False):
    """Write returns.txt, one line per record; returns its path."""
    path = Path(out_dir) / "returns.txt"
    lines = ["id;city"] + [str(r["id"]) + ";" + str(r["city"]) for r in records]
    if not dry_run:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
