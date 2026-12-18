"""The writer several exporters share."""
from pathlib import Path


def write_lines(out_dir, name, lines, dry_run=False):
    """Write the lines to `name` in out_dir; returns the path."""
    path = Path(out_dir) / "logs" / name
    if dry_run:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    return path
