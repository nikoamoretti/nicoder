"""The commands. Each takes the items and the parsed arguments and returns (exit code, text to print)."""
import argparse
import copy
import csv

from stock import store

CHANGING = ("add", "receive", "ship", "move", "import")
BAD_QUANTITY = "Quantity must be a whole number above 0"


def _quantity(text):
    """The quantity as a whole number above 0, or None."""
    try:
        value = int(text)
    except ValueError:
        return None
    return value if value > 0 else None


def _held(item, location):
    return item["stock"].get(location, 0)


def _set(item, location, quantity):
    if quantity:
        item["stock"][location] = quantity
    else:
        item["stock"].pop(location, None)


def add(items, args):
    sku = args.sku.upper()
    if sku in items:
        return 1, f"{sku} already exists"
    items[sku] = {"name": args.name, "stock": {}}
    return 0, f"Added {sku}"


def receive(items, args):
    sku, location = args.sku.upper(), args.location.lower()
    if sku not in items:
        return 1, f"No item {sku}"
    quantity = _quantity(args.qty)
    if quantity is None:
        return 1, BAD_QUANTITY
    _set(items[sku], location, _held(items[sku], location) + quantity)
    return 0, f"{sku}: {_held(items[sku], location)} at {location}"


def ship(items, args):
    sku, location = args.sku.upper(), args.location.lower()
    if sku not in items:
        return 1, f"No item {sku}"
    quantity = _quantity(args.qty)
    if quantity is None:
        return 1, BAD_QUANTITY
    held = _held(items[sku], location)
    if held < quantity:
        return 1, f"Only {held} of {sku} at {location}"
    _set(items[sku], location, held - quantity)
    return 0, f"{sku}: {_held(items[sku], location)} at {location}"


def move(items, args):
    sku, source, target = args.sku.upper(), args.source.lower(), args.target.lower()
    if sku not in items:
        return 1, f"No item {sku}"
    quantity = _quantity(args.qty)
    if quantity is None:
        return 1, BAD_QUANTITY
    held = _held(items[sku], source)
    if held < quantity:
        return 1, f"Only {held} of {sku} at {source}"
    _set(items[sku], source, held - quantity)
    _set(items[sku], target, _held(items[sku], target) + quantity)
    return 0, f"{sku}: {_held(items[sku], source)} at {source}, {_held(items[sku], target)} at {target}"


def import_(items, args):
    with open(args.path, newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))[1:]
    parsed = []
    for number, row in enumerate(rows, start=1):
        try:
            quantity = int(row[3])
        except (ValueError, IndexError):
            return 1, f"Row {number}: bad quantity"
        if quantity < 0:
            return 1, f"Row {number}: bad quantity"
        parsed.append((row[0].upper(), row[1], row[2].lower(), quantity))
    for sku, name, location, quantity in parsed:
        item = items.setdefault(sku, {"name": name, "stock": {}})
        _set(item, location, quantity)
    return 0, f"Imported {len(parsed)} rows"


def list_(items, args):
    lines = []
    for sku in sorted(items):
        item = items[sku]
        if args.location is None:
            shown = sum(item["stock"].values())
        else:
            shown = _held(item, args.location)
            if not shown:
                continue
        if args.low is None or shown <= args.low:
            lines.append(f"{sku}\t{item['name']}\t{shown}")
    return 0, "\n".join(lines)


def report(items, args):
    units, held = {}, {}
    for item in items.values():
        for location, quantity in item["stock"].items():
            units[location] = units.get(location, 0) + quantity
            held[location] = held.get(location, 0) + 1
    lines = [f"{location}\t{units[location]}\t{held[location]}" for location in sorted(units)]
    stocked = sum(1 for item in items.values() if item["stock"])
    return 0, "\n".join([*lines, f"total\t{sum(units.values())}\t{stocked}"])


def export(items, args):
    rows = [(sku, item["name"], location, quantity)
            for sku, item in sorted(items.items()) for location, quantity in sorted(item["stock"].items())]
    with open(args.path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["sku", "name", "location", "quantity"])
        writer.writerows(rows)
    return 0, f"Exported {len(rows)} rows"


COMMANDS = {"add": add, "receive": receive, "ship": ship, "move": move, "import": import_, "list": list_,
            "report": report, "export": export}


def _parser():
    parser = argparse.ArgumentParser(prog="stock")
    parser.add_argument("--file", default="stock.json")
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("add")
    sub.add_argument("sku")
    sub.add_argument("name")
    for name in ("receive", "ship"):
        sub = commands.add_parser(name)
        sub.add_argument("sku")
        sub.add_argument("qty")
        sub.add_argument("location")
    sub = commands.add_parser("move")
    sub.add_argument("sku")
    sub.add_argument("qty")
    sub.add_argument("source")
    sub.add_argument("target")
    for name in ("import", "export"):
        commands.add_parser(name).add_argument("path")
    sub = commands.add_parser("list")
    sub.add_argument("--location", type=str.lower)
    sub.add_argument("--low", type=int)
    commands.add_parser("report")
    commands.add_parser("undo")
    return parser


def main(argv):
    """Run one command: print its line(s), return its exit code."""
    args = _parser().parse_args(argv)
    data = store.load(args.file)
    if args.command == "undo":
        if not data["history"]:
            print("Nothing to undo")
            return 1
        name, data["items"] = data["history"].pop()
        store.save(args.file, data)
        print(f"Undid {name}")
        return 0
    before = copy.deepcopy(data["items"])
    code, text = COMMANDS[args.command](data["items"], args)
    if code == 0 and args.command in CHANGING:
        data["history"].append([args.command, before])
        store.save(args.file, data)
    if text:
        print(text)
    return code
