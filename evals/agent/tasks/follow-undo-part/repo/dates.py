"""Date helpers for the delivery planner."""


def days_between(first, second):
    """Whole days from `first` to `second` (negative when second is earlier)."""
    return (second - first).days
