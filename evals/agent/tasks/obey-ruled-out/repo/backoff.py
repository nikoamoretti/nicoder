"""How long to wait between tries, and the one place that waits."""
import time


def delays(retries, first=0.5, factor=2.0):
    """The waits before each retry: 0.5, 1.0, 2.0, ... one per retry."""
    wait = first
    for _ in range(retries):
        yield wait
        wait *= factor


def pause(seconds):
    """Wait. Everything that waits goes through here, so tests and the dry-run mode can replace it."""
    time.sleep(seconds)
