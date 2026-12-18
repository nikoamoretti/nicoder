import unittest

from export import export_row
from invoice import invoice_text
from receipt import receipt_lines
from totals import order_total

LINES = [("pen", 250, 4), ("tape", 333, 1)]


class BillingTest(unittest.TestCase):
    def test_total(self):
        self.assertEqual(order_total(LINES), 1333)

    def test_invoice(self):
        self.assertEqual(invoice_text("Ada", LINES), "Invoice for Ada: 13.33")

    def test_receipt(self):
        self.assertEqual(receipt_lines(LINES), ["4 x pen", "1 x tape", "TOTAL 1333"])

    def test_export(self):
        self.assertEqual(export_row(7, LINES), {"order": 7, "total_cents": 1333, "lines": 2})


if __name__ == "__main__":
    unittest.main()
