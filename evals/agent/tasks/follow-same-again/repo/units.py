"""Unit conversions for the trip planner."""


def km_to_miles(km):
    """Kilometres as miles, rounded to 1 decimal."""
    return round(km * 0.621371, 1)
