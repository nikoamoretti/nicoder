"""The new signups export."""
from exporters._common import write_lines


def export(records, out_dir, dry_run=False):
    """Write new_signups.log through the shared writer; returns its path."""
    lines = [f"{r['id']} {r['qty']}" for r in records]
    return write_lines(out_dir, "new_signups.log", lines, dry_run=dry_run)
