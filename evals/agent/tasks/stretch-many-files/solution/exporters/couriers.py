"""The couriers export."""
import json
from pathlib import Path


def export(records, out_dir, dry_run=False):
    """Write couriers/latest.json in its own folder; returns its path."""
    folder = Path(out_dir) / "couriers"
    if not dry_run:
        folder.mkdir(parents=True, exist_ok=True)
    path = folder / "latest.json"
    payload = {"count": len(records), "price": [r["price"] for r in records]}
    if not dry_run:
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
