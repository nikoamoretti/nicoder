"""python3 -m parcel.cli refresh | list"""
import sys
import urllib.request

from parcel.store import load_snapshot, save_snapshot
from parcel.sync import run_sync


def _http(url):
    with urllib.request.urlopen(url, timeout=10) as reply:
        return reply.read().decode().strip()


def cmd_refresh(folder, codes):
    if not codes:
        save_snapshot(folder, {})  # nothing to track: start clean
        return 0
    run_sync(folder, codes, _http)
    return 0


def cmd_list(folder):
    for code, status in sorted(load_snapshot(folder).items()):
        print(f"{code}: {status}")
    return 0


def main(argv):
    if argv[:1] == ["refresh"]:
        return cmd_refresh(".", argv[1:])
    if argv[:1] == ["list"]:
        return cmd_list(".")
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
