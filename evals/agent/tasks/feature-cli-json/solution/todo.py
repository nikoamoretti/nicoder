"""A tiny to-do list kept in a JSON file."""
import argparse
import json
import sys
from pathlib import Path


def load(path):
    """The items in the file, or none when it does not exist yet."""
    return json.loads(path.read_text()) if path.exists() else []


def save(path, items):
    path.write_text(json.dumps(items, indent=2))


def main(argv=None, out=None):
    """Run one command. Returns the exit code."""
    out = out or sys.stdout
    parser = argparse.ArgumentParser(prog="todo")
    parser.add_argument("--file", default="todo.json")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("add").add_argument("text")
    commands.add_parser("list").add_argument("--json", action="store_true")
    commands.add_parser("done").add_argument("id", type=int)
    args = parser.parse_args(argv)
    path = Path(args.file)
    items = load(path)
    if args.command == "add":
        item = {"id": max((row["id"] for row in items), default=0) + 1, "text": args.text, "done": False}
        items.append(item)
        save(path, items)
        print(f"Added {item['id']}", file=out)
    elif args.command == "list":
        if args.json:
            print(json.dumps(items), file=out)
        else:
            for row in items:
                print(f"{row['id']}. [{'x' if row['done'] else ' '}] {row['text']}", file=out)
    elif args.command == "done":
        for row in items:
            if row["id"] == args.id:
                row["done"] = True
                save(path, items)
                print(f"Done {args.id}", file=out)
                return 0
        print(f"No item {args.id}", file=out)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
