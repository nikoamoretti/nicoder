"""Run every exporter: python3 run.py OUT_DIR"""
import importlib
import json
import sys
from pathlib import Path

from exporters.registry import EXPORTERS

HERE = Path(__file__).resolve().parent


def main(argv):
    out_dir = Path(argv[0])
    out_dir.mkdir(parents=True, exist_ok=True)
    records = json.loads((HERE / "records.json").read_text(encoding="utf-8"))
    for name in EXPORTERS:
        module = importlib.import_module(f"exporters.{name}")
        result = module.export(records, out_dir)
        for path in result if isinstance(result, list) else [result]:
            print("wrote", Path(path).relative_to(out_dir).as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
