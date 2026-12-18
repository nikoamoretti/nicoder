"""Greetings for the hallway display."""
import strings


def greet_morning(name):
    return strings.MORNING.format(name=name)


def greet_evening(name):
    return strings.EVENING.format(name=name)


def greet_night(name):
    return strings.NIGHT.format(name=name)
