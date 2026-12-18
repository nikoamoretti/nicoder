"""One round: ask for every parcel, keep the answers, report what changed."""
from parcel.net import fetch_status
from parcel.notify import announce
from parcel.store import load_snapshot, save_snapshot


def run_sync(folder, codes, transport):
    before = load_snapshot(folder)
    now = {code: fetch_status(code, transport) for code in codes}
    save_snapshot(folder, now)
    changed = {code: status for code, status in now.items() if before.get(code) != status}
    for code, status in sorted(changed.items()):
        announce(code, status)
    return changed
