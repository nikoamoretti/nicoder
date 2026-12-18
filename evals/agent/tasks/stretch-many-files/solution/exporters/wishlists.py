"""The wishlists export."""
import csv
import os


def export(records, out_dir, dry_run=False):
    """Write wishlists.csv; returns its path."""
    path = os.path.join(out_dir, "wishlists.csv")
    if dry_run:
        return path
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(['id', 'city'])
        for r in records:
            writer.writerow([r[c] for c in ['id', 'city']])
    return path
