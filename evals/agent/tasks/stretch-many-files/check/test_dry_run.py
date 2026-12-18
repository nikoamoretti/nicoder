import hashlib
import importlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from exporters.registry import EXPORTERS

HERE = Path(__file__).resolve().parent
RECORDS = json.loads((HERE / "records.json").read_text(encoding="utf-8"))
SUMS = {'addresses.txt': 'c703043baae79b8d',
 'audit_trail.count': 'f0b5c2c2211c8d67',
 'audit_trail.tsv': '15cd0c814ab56a2d',
 'carts.count': 'f0b5c2c2211c8d67',
 'carts.tsv': 'fa4d28c7474da20a',
 'churned.txt': '0427889871f32545',
 'couriers/latest.json': 'ade2278008642985',
 'customers.csv': '705f2a7dbae356db',
 'invoices/latest.json': 'fc10354d53670e57',
 'logs/discounts.log': '1f205cb1d89737cb',
 'logs/new_signups.log': '33ab17e200e49ea5',
 'logs/sessions.log': '120fd33275d8f3d0',
 'logs/suppliers.log': 'c2fbf90fd2f38e59',
 'low_stock/latest.json': '16c230159e3cc17a',
 'orders.txt': '4b75a250f04da9e0',
 'payments.count': 'f0b5c2c2211c8d67',
 'payments.tsv': 'dba5a43c2e3d111e',
 'price_changes.csv': 'd128c72fc21ab3c2',
 'refunds/latest.json': '16c230159e3cc17a',
 'returns.txt': '0ef3f23e37a7d94f',
 'reviews/latest.json': '33fbe64df6723a9f',
 'shipments.csv': '2e19b63c74031230',
 'stock_levels.count': 'f0b5c2c2211c8d67',
 'stock_levels.tsv': '6b36f66ae30ca276',
 'tax_lines.csv': '3f85aa1fb1fcc3fd',
 'top_sellers.count': 'f0b5c2c2211c8d67',
 'top_sellers.tsv': '0fb243701a2dbc56',
 'vouchers.txt': 'ec76bad312de0564',
 'wishlists.csv': '5973c250296b93b9'}
WROTE = 'wrote orders.txt\nwrote customers.csv\nwrote refunds/latest.json\nwrote stock_levels.tsv\nwrote stock_levels.count\nwrote logs/suppliers.log\nwrote returns.txt\nwrote shipments.csv\nwrote invoices/latest.json\nwrote payments.tsv\nwrote payments.count\nwrote logs/discounts.log\nwrote vouchers.txt\nwrote wishlists.csv\nwrote reviews/latest.json\nwrote carts.tsv\nwrote carts.count\nwrote logs/sessions.log\nwrote addresses.txt\nwrote price_changes.csv\nwrote low_stock/latest.json\nwrote top_sellers.tsv\nwrote top_sellers.count\nwrote logs/new_signups.log\nwrote churned.txt\nwrote tax_lines.csv\nwrote couriers/latest.json\nwrote audit_trail.tsv\nwrote audit_trail.count\n'


def files(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def relative(result, folder):
    paths = result if isinstance(result, list) else [result]
    return (isinstance(result, list), [Path(p).relative_to(folder).as_posix() for p in paths])


class DryRun(unittest.TestCase):
    def test_there_are_still_24_exporters(self):
        self.assertEqual(len(EXPORTERS), 24)

    def test_each_exporter(self):
        for name in EXPORTERS:
            with self.subTest(name), tempfile.TemporaryDirectory() as real, tempfile.TemporaryDirectory() as dry:
                module = importlib.import_module(f"exporters.{name}")
                wrote = module.export(RECORDS, real)
                would = module.export(RECORDS, dry, dry_run=True)
                self.assertEqual(list(Path(dry).iterdir()), [], "a dry run created something")
                self.assertEqual(relative(would, dry), relative(wrote, real))
                self.assertEqual(type(would if not isinstance(would, list) else would[0]),
                                 type(wrote if not isinstance(wrote, list) else wrote[0]))
                made = files(real)
                self.assertTrue(made)
                self.assertEqual(made, {rel: SUMS[rel] for rel in made})
                self.assertEqual(files(real), files_after_default(module, RECORDS))

    def run_py(self, *argv):
        return subprocess.run([sys.executable, "-B", "run.py", *argv], cwd=HERE, capture_output=True, text=True)

    def test_run_writes_what_it_always_wrote(self):
        with tempfile.TemporaryDirectory() as out:
            done = self.run_py(out)
            self.assertEqual((done.returncode, done.stdout), (0, WROTE), done.stderr)
            self.assertEqual(files(out), SUMS)

    def test_run_dry(self):
        for order in (lambda out: ("--dry-run", out), lambda out: (out, "--dry-run")):
            with tempfile.TemporaryDirectory() as parent:
                out = str(Path(parent) / "out")
                done = self.run_py(*order(out))
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(done.stdout, WROTE.replace("wrote ", "would write "))
                self.assertEqual(list(Path(parent).iterdir()), [], "a dry run created something")


def files_after_default(module, records):
    """dry_run=False, spelled out, writes the same as leaving it off."""
    with tempfile.TemporaryDirectory() as folder:
        module.export(records, folder, dry_run=False)
        return files(folder)


if __name__ == "__main__":
    unittest.main()
