"""The price changes export."""
import csv
import os


def export(records, out_dir):
    """Write price_changes.csv; returns its path."""
    path = os.path.join(out_dir, "price_changes.csv")
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(['name', 'qty', 'price'])
        for r in records:
            writer.writerow([r[c] for c in ['name', 'qty', 'price']])
    return path
