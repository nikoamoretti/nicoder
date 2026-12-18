"""Merge time ranges for the booking calendar."""


def merge(ranges):
    """Merge ranges that overlap or touch. A range is (start, end) with start <= end. The input is not changed."""
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged
