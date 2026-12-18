"""Fetch a page through a transport: a function (url) -> text."""


def fetch(url, transport):
    """The text at `url`."""
    return transport(url)
