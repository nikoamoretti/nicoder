"""The cache file: the last status seen for each parcel."""
import json
from pathlib import Path

from parcel.config import CACHE_FILE


def load_snapshot(folder):
    path = Path(folder) / CACHE_FILE
    return json.loads(path.read_text()) if path.exists() else {}


def _write_cache(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
    tmp.replace(path)


def save_snapshot(folder, statuses):
    """Keep the statuses for next time."""
    _write_cache(Path(folder) / CACHE_FILE, statuses)
