"""The top sellers export."""
from pathlib import Path


def export(records, out_dir, dry_run=False):
    """Write top_sellers.tsv and its count file; returns both paths."""
    out = Path(out_dir)
    data = out / "top_sellers.tsv"
    index = out / "top_sellers.count"
    if dry_run:
        return [data, index]
    data.write_text("".join("\t".join(str(r[c]) for c in ['id', 'name']) + "\n" for r in records), encoding="utf-8")
    index.write_text(f"{len(records)}\n", encoding="utf-8")
    return [data, index]
