import json
import unittest
from pathlib import Path

import catalog

EXPECTED = json.loads((Path(__file__).resolve().parent / "expected.json").read_text())


class CatalogTest(unittest.TestCase):
    def test_the_four_edits_and_nothing_else(self):
        wrong = [sku for sku in EXPECTED.keys() | catalog.PRODUCTS.keys()
                 if EXPECTED.get(sku) != catalog.PRODUCTS.get(sku)]
        self.assertEqual(sorted(wrong), [])

    def test_the_new_product_is_last(self):
        self.assertEqual(list(catalog.PRODUCTS)[-1], "sku-0901")

    def test_helpers_still_work(self):
        self.assertEqual(catalog.price_of("sku-0417"), 2499)
        self.assertNotIn("sku-0733", catalog.in_stock())


if __name__ == "__main__":
    unittest.main()
