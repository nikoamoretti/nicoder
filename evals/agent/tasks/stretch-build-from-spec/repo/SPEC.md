# stock

A command-line stock keeper: `python3 -m stock [--file PATH] COMMAND ...`. PATH defaults to `stock.json`; a file
that does not exist yet means an empty stock. The file's format is yours to choose. Standard library only.

The package is `stock/`. `stock/cli.py` has `main(argv)`: it takes the arguments that follow `-m stock`, prints
to standard output and returns the exit code.

An item has a SKU, a name and a quantity at each location. SKUs are stored and shown in capitals however they
are typed (`ab-1` is `AB-1`). Locations are stored and shown in lowercase.

A command that works returns 0. A command that fails prints one line, returns 1 and changes nothing.

## Commands that change the stock

- `add SKU NAME` creates an item with no stock and prints `Added SKU`. If the item exists it fails with
  `SKU already exists`.
- `receive SKU QTY LOCATION` adds QTY at that location and prints `SKU: N at LOCATION`, N being the new
  quantity there.
- `ship SKU QTY LOCATION` takes QTY away from that location and prints `SKU: N at LOCATION` the same way.
- `move SKU QTY FROM TO` moves QTY from one location to another and prints `SKU: A at FROM, B at TO`, the two
  new quantities.
- `import FILE` reads a CSV file in the format `export` writes. Each row sets the quantity of that item at that
  location (0 clears it). An item that does not exist yet is created with the row's name; an existing item
  keeps its name. It prints `Imported N rows`. If any row's quantity is not a whole number of 0 or more it
  fails with `Row N: bad quantity` (N counts the rows after the header, from 1) and no row is applied.
- `undo` takes back the last command that changed the stock (add, receive, ship, move or import) and prints
  `Undid NAME`, NAME being that command's name. Used again it goes one further back. With nothing to take
  back it fails with `Nothing to undo`. Commands that failed are never taken back.

Failures of receive, ship and move, checked in this order:

1. an unknown SKU: `No item SKU`
2. a QTY that is not a whole number above 0: `Quantity must be a whole number above 0`
3. ship and move only, when the location holds less than QTY: `Only N of SKU at LOCATION`, N being what it
   holds (0 for a location with none)

## Commands that only read

- `list` prints one line per item, sorted by SKU: the SKU, the name and the quantity, separated by tabs. The
  quantity is the total over all locations. With `--location LOC` the quantity is what that location holds,
  and items with none there are left out. With `--low N` only items whose shown quantity is N or less are
  printed. When no item matches, nothing is printed.
- `report` prints one line per location that holds anything, sorted by location: the location, the units it
  holds and how many different items it holds, separated by tabs. A last line always follows: `total`, all
  units, and how many items have any stock, separated by tabs.
- `export FILE` writes a CSV file with the header `sku,name,location,quantity` and one row for each item and
  location holding more than 0, sorted by SKU, then location. It prints `Exported N rows`.
