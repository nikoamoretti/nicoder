"""The stock file: the items and, for undo, the stock as it was before each change."""
import json
from pathlib import Path


def load(path):
    """{"items": {sku: {"name": str, "stock": {location: quantity}}}, "history": [[command, items before]]}."""
    path = Path(path)
    if not path.exists():
        return {"items": {}, "history": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
