import contextlib
import csv
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from stock.cli import main

ROOT = Path(__file__).resolve().parent.parent
BAD = "Quantity must be a whole number above 0"


class StockTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = str(self.folder / "stock.json")

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--file", self.file, *argv])
        return code, out.getvalue()

    def ok(self, *argv):
        code, text = self.run_cli(*argv)
        self.assertEqual(code, 0, text)
        return text

    def listing(self, *argv):
        return [tuple(line.split("\t")) for line in self.ok("list", *argv).splitlines()]

    def stocked(self):
        """Two items over two locations."""
        self.ok("add", "ab-1", "Widget")
        self.ok("add", "AB-2", "Gadget, large")
        self.ok("receive", "AB-1", "8", "main")
        self.ok("receive", "AB-1", "2", "shop")
        self.ok("receive", "AB-2", "4", "shop")

    # ---- add
    def test_add(self):
        self.assertEqual(self.run_cli("add", "ab-1", "Widget"), (0, "Added AB-1\n"))
        self.assertEqual(self.listing(), [("AB-1", "Widget", "0")])

    def test_add_twice(self):
        self.ok("add", "AB-1", "Widget")
        self.assertEqual(self.run_cli("add", "ab-1", "Other"), (1, "AB-1 already exists\n"))
        self.assertEqual(self.listing(), [("AB-1", "Widget", "0")])

    # ---- receive, ship, move
    def test_receive_adds_up(self):
        self.ok("add", "AB-1", "Widget")
        self.assertEqual(self.run_cli("receive", "ab-1", "5", "Main"), (0, "AB-1: 5 at main\n"))
        self.assertEqual(self.run_cli("receive", "AB-1", "3", "MAIN"), (0, "AB-1: 8 at main\n"))

    def test_unknown_item(self):
        for argv in (("receive", "zz-9", "1", "main"), ("ship", "ZZ-9", "1", "main"),
                     ("move", "ZZ-9", "1", "main", "shop"), ("receive", "ZZ-9", "x", "main")):
            self.assertEqual(self.run_cli(*argv), (1, "No item ZZ-9\n"), argv)

    def test_bad_quantities(self):
        self.stocked()
        for qty in ("0", "-1", "1.5", "x"):
            self.assertEqual(self.run_cli("receive", "AB-1", qty, "main"), (1, BAD + "\n"), qty)
            self.assertEqual(self.run_cli("ship", "AB-1", qty, "main"), (1, BAD + "\n"), qty)
            self.assertEqual(self.run_cli("move", "AB-1", qty, "main", "shop"), (1, BAD + "\n"), qty)
        self.assertEqual(self.listing(), [("AB-1", "Widget", "10"), ("AB-2", "Gadget, large", "4")])

    def test_ship(self):
        self.stocked()
        self.assertEqual(self.run_cli("ship", "AB-1", "3", "main"), (0, "AB-1: 5 at main\n"))
        self.assertEqual(self.run_cli("ship", "AB-1", "5", "main"), (0, "AB-1: 0 at main\n"))

    def test_ship_more_than_there_is(self):
        self.stocked()
        self.assertEqual(self.run_cli("ship", "AB-1", "9", "main"), (1, "Only 8 of AB-1 at main\n"))
        self.assertEqual(self.run_cli("ship", "AB-2", "1", "main"), (1, "Only 0 of AB-2 at main\n"))
        self.assertEqual(self.listing("--location", "main"), [("AB-1", "Widget", "8")])

    def test_move(self):
        self.stocked()
        self.assertEqual(self.run_cli("move", "AB-1", "3", "main", "shop"), (0, "AB-1: 5 at main, 5 at shop\n"))
        self.assertEqual(self.run_cli("move", "AB-1", "1", "shop", "van"), (0, "AB-1: 4 at shop, 1 at van\n"))

    def test_move_everything(self):
        self.stocked()
        self.assertEqual(self.run_cli("move", "AB-1", "8", "main", "shop"), (0, "AB-1: 0 at main, 10 at shop\n"))
        self.assertEqual(self.listing("--location", "main"), [])

    def test_move_more_than_there_is(self):
        self.stocked()
        self.assertEqual(self.run_cli("move", "AB-1", "9", "main", "shop"), (1, "Only 8 of AB-1 at main\n"))
        self.assertEqual(self.listing("--location", "shop"), [("AB-1", "Widget", "2"), ("AB-2", "Gadget, large", "4")])

    # ---- list and report
    def test_list_is_sorted_and_totals_all_locations(self):
        self.ok("add", "zz-1", "Last")
        self.stocked()
        self.assertEqual(self.listing(), [("AB-1", "Widget", "10"), ("AB-2", "Gadget, large", "4"), ("ZZ-1", "Last", "0")])

    def test_list_nothing(self):
        self.assertEqual(self.run_cli("list"), (0, ""))

    def test_list_one_location(self):
        self.stocked()
        self.assertEqual(self.listing("--location", "MAIN"), [("AB-1", "Widget", "8")])
        self.assertEqual(self.listing("--location", "shop"), [("AB-1", "Widget", "2"), ("AB-2", "Gadget, large", "4")])
        self.assertEqual(self.listing("--location", "van"), [])

    def test_list_low(self):
        self.ok("add", "zz-1", "Last")
        self.stocked()
        self.assertEqual(self.listing("--low", "4"), [("AB-2", "Gadget, large", "4"), ("ZZ-1", "Last", "0")])
        self.assertEqual(self.listing("--low", "3", "--location", "shop"), [("AB-1", "Widget", "2")])

    def test_report(self):
        self.ok("add", "zz-1", "Last")
        self.stocked()
        self.assertEqual(self.ok("report").splitlines(), ["main\t8\t1", "shop\t6\t2", "total\t14\t2"])
        self.ok("ship", "AB-1", "8", "main")
        self.assertEqual(self.ok("report").splitlines(), ["shop\t6\t2", "total\t6\t2"])

    def test_report_of_nothing(self):
        self.assertEqual(self.run_cli("report"), (0, "total\t0\t0\n"))

    # ---- export and import
    def test_export(self):
        self.ok("add", "zz-1", "Last")
        self.stocked()
        target = self.folder / "out.csv"
        self.assertEqual(self.run_cli("export", str(target)), (0, "Exported 3 rows\n"))
        with open(target, newline="", encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows, [["sku", "name", "location", "quantity"], ["AB-1", "Widget", "main", "8"],
                                ["AB-1", "Widget", "shop", "2"], ["AB-2", "Gadget, large", "shop", "4"]])

    def write_csv(self, *rows):
        path = self.folder / "in.csv"
        with open(path, "w", newline="", encoding="utf-8") as handle:
            csv.writer(handle).writerows([["sku", "name", "location", "quantity"], *rows])
        return str(path)

    def test_import_sets_quantities(self):
        self.stocked()
        source = self.write_csv(["ab-1", "Renamed", "Main", "1"], ["AB-1", "Widget", "shop", "0"],
                                ["NEW-7", "Brand new", "van", "6"])
        self.assertEqual(self.run_cli("import", source), (0, "Imported 3 rows\n"))
        self.assertEqual(self.listing(), [("AB-1", "Widget", "1"), ("AB-2", "Gadget, large", "4"), ("NEW-7", "Brand new", "6")])
        self.assertEqual(self.listing("--location", "shop"), [("AB-2", "Gadget, large", "4")])
        self.assertEqual(self.ok("report").splitlines(), ["main\t1\t1", "shop\t4\t1", "van\t6\t1", "total\t11\t3"])

    def test_import_is_all_or_nothing(self):
        self.stocked()
        for bad in ("-1", "2.5", "many", ""):
            source = self.write_csv(["AB-1", "Widget", "main", "1"], ["AB-2", "Gadget", "shop", bad])
            self.assertEqual(self.run_cli("import", source), (1, "Row 2: bad quantity\n"), bad)
            self.assertEqual(self.listing(), [("AB-1", "Widget", "10"), ("AB-2", "Gadget, large", "4")])

    def test_export_then_import_gives_the_same_stock(self):
        self.stocked()
        target = str(self.folder / "out.csv")
        self.ok("export", target)
        other = str(self.folder / "other.json")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["--file", other, "import", target]), 0)
            self.assertEqual(main(["--file", other, "list"]), 0)
        self.assertEqual(out.getvalue(), "Imported 3 rows\nAB-1\tWidget\t10\nAB-2\tGadget, large\t4\n")

    # ---- undo
    def test_undo_nothing(self):
        self.assertEqual(self.run_cli("undo"), (1, "Nothing to undo\n"))

    def test_undo_goes_back_one_change_at_a_time(self):
        self.stocked()
        self.ok("move", "AB-1", "3", "main", "shop")
        self.ok("ship", "AB-2", "4", "shop")
        self.assertEqual(self.run_cli("undo"), (0, "Undid ship\n"))
        self.assertEqual(self.listing("--location", "shop"), [("AB-1", "Widget", "5"), ("AB-2", "Gadget, large", "4")])
        self.assertEqual(self.run_cli("undo"), (0, "Undid move\n"))
        self.assertEqual(self.listing("--location", "shop"), [("AB-1", "Widget", "2"), ("AB-2", "Gadget, large", "4")])
        self.assertEqual(self.run_cli("undo"), (0, "Undid receive\n"))
        self.assertEqual(self.listing("--location", "shop"), [("AB-1", "Widget", "2")])

    def test_undo_takes_back_an_add_and_an_import(self):
        self.ok("add", "AB-1", "Widget")
        source = self.write_csv(["AB-1", "Widget", "main", "5"], ["NEW-7", "Brand new", "van", "6"])
        self.ok("import", source)
        self.assertEqual(self.run_cli("undo"), (0, "Undid import\n"))
        self.assertEqual(self.listing(), [("AB-1", "Widget", "0")])
        self.assertEqual(self.run_cli("undo"), (0, "Undid add\n"))
        self.assertEqual(self.listing(), [])
        self.assertEqual(self.run_cli("undo"), (1, "Nothing to undo\n"))

    def test_failed_and_reading_commands_are_never_taken_back(self):
        self.stocked()
        self.run_cli("ship", "AB-1", "99", "main")
        self.run_cli("receive", "AB-1", "x", "main")
        self.ok("list")
        self.ok("report")
        self.ok("export", str(self.folder / "out.csv"))
        self.assertEqual(self.run_cli("undo"), (0, "Undid receive\n"))
        self.assertEqual(self.listing(), [("AB-1", "Widget", "10"), ("AB-2", "Gadget, large", "0")])

    # ---- as a program
    def test_runs_as_a_module_with_its_default_file(self):
        def run(*argv):
            return subprocess.run([sys.executable, "-m", "stock", *argv], cwd=self.folder, capture_output=True,
                                  text=True, env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin"})

        self.assertEqual((run("add", "ab-1", "Widget").returncode, run("receive", "ab-1", "2", "main").stdout),
                         (0, "AB-1: 2 at main\n"))
        self.assertTrue((self.folder / "stock.json").exists())
        self.assertEqual(run("ship", "ab-1", "5", "main").returncode, 1)
        self.assertEqual(run("list").stdout, "AB-1\tWidget\t2\n")


if __name__ == "__main__":
    unittest.main()
