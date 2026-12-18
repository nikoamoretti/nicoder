"""Fetch a page through a transport: a function (url) -> text."""
import backoff

RETRIES = 3


def fetch(url, transport):
    """The text at `url`. A timeout is tried again, RETRIES more times, with a growing wait in between."""
    waits = backoff.delays(RETRIES)
    while True:
        try:
            return transport(url)
        except TimeoutError:
            wait = next(waits, None)
            if wait is None:
                raise
            backoff.pause(wait)
