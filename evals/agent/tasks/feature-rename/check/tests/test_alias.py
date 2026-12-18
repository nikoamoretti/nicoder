import io
import unittest
import warnings

import cli
import totals

LINES = [("pen", 250, 4)]


class AliasTest(unittest.TestCase):
    def test_old_name_warns_and_still_works(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            self.assertEqual(totals.calc_total(LINES), 1000)
        self.assertTrue(any(issubclass(item.category, DeprecationWarning) for item in caught))

    def test_new_name_does_not_warn(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            self.assertEqual(totals.order_total(LINES), 1000)

    def test_cli_does_not_warn(self):
        import contextlib

        out = io.StringIO()
        with warnings.catch_warnings(), contextlib.redirect_stdout(out):
            warnings.simplefilter("error")
            self.assertEqual(cli.main(["pen:250:4"]), 0)
        self.assertEqual(out.getvalue().strip(), "1000")


if __name__ == "__main__":
    unittest.main()
