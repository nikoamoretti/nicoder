"""The payments export."""
from pathlib import Path


def export(records, out_dir):
    """Write payments.tsv and its count file; returns both paths."""
    out = Path(out_dir)
    data = out / "payments.tsv"
    index = out / "payments.count"
    data.write_text("".join("\t".join(str(r[c]) for c in ['name', 'city']) + "\n" for r in records), encoding="utf-8")
    index.write_text(f"{len(records)}\n", encoding="utf-8")
    return [data, index]
