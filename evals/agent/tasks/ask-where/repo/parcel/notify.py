"""Telling the user."""

# TODO: a weekly email digest (config.EMAIL_DIGEST) was planned and never built.


def announce(code, status):
    """One line in the terminal per changed parcel."""
    print(f"{code}: {status}")
