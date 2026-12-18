"""Unit conversions for the trip planner."""


def km_to_miles(km):
    """Kilometres as miles, rounded to 1 decimal."""
    return round(km * 0.621371, 1)


def celsius_to_fahrenheit(c):
    """Degrees Celsius as Fahrenheit, rounded to 1 decimal."""
    return round(c * 9 / 5 + 32, 1)


def celsius_to_kelvin(c):
    """Degrees Celsius as Kelvin, rounded to 1 decimal."""
    return round(c + 273.15, 1)
