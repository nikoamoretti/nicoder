"""The tax lines export."""
import csv
import os


def export(records, out_dir, dry_run=False):
    """Write tax_lines.csv; returns its path."""
    path = os.path.join(out_dir, "tax_lines.csv")
    if dry_run:
        return path
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(['id', 'price'])
        for r in records:
            writer.writerow([r[c] for c in ['id', 'price']])
    return path
