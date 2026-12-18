"""The sessions export."""
from exporters._common import write_lines


def export(records, out_dir, dry_run=False):
    """Write sessions.log through the shared writer; returns its path."""
    lines = [f"{r['name']} {r['city']}" for r in records]
    return write_lines(out_dir, "sessions.log", lines, dry_run=dry_run)
