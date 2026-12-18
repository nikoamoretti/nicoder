"""The customers export."""
import csv
import os


def export(records, out_dir):
    """Write customers.csv; returns its path."""
    path = os.path.join(out_dir, "customers.csv")
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(['id', 'qty'])
        for r in records:
            writer.writerow([r[c] for c in ['id', 'qty']])
    return path
