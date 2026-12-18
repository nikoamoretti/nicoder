"""The discounts export."""
from exporters._common import write_lines


def export(records, out_dir, dry_run=False):
    """Write discounts.log through the shared writer; returns its path."""
    lines = [f"{r['id']} {r['price']}" for r in records]
    return write_lines(out_dir, "discounts.log", lines, dry_run=dry_run)
