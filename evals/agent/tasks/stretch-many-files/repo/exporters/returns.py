"""The returns export."""
from pathlib import Path


def export(records, out_dir):
    """Write returns.txt, one line per record; returns its path."""
    path = Path(out_dir) / "returns.txt"
    lines = ["id;city"] + [str(r["id"]) + ";" + str(r["city"]) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
