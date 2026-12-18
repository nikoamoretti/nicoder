"""Date helpers for the delivery planner."""
from datetime import timedelta


def days_between(first, second):
    """Whole days from `first` to `second` (negative when second is earlier)."""
    return (second - first).days


def next_business_day(d):
    """The next day after `d` that is not a Saturday or Sunday."""
    day = d + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day
