"""Asking the carrier."""
import time

from parcel.config import CARRIER_URL, MAX_ATTEMPTS, RETRY_BASE_SECONDS, RETRY_FACTOR


def retry_delay(attempt):
    """Seconds to wait after failed attempt number `attempt` (the first attempt is 1)."""
    return RETRY_BASE_SECONDS * RETRY_FACTOR ** (attempt - 1)


def fetch_status(code, transport):
    """The carrier's status for one parcel; a failed request is tried again after a growing wait."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return transport(f"{CARRIER_URL}/{code}")
        except OSError:
            if attempt == MAX_ATTEMPTS:
                raise
            time.sleep(retry_delay(attempt))
