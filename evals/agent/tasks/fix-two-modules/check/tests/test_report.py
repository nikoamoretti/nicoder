import unittest

from report import render


def amounts(text):
    return [row.split()[-1] for row in text.splitlines()]


class ReportTest(unittest.TestCase):
    def test_no_discount(self):
        self.assertEqual(amounts(render([("pen", 250, 4, 0)])), ["10.00", "10.00"])

    def test_discount_on_the_whole_line(self):
        # 3 x 3.33 = 9.99, minus 10% = 8.991 -> 8.99
        self.assertEqual(amounts(render([("tape", 333, 3, 10)])), ["8.99", "8.99"])

    def test_half_a_cent_rounds_up(self):
        self.assertEqual(amounts(render([("clip", 5, 1, 50)])), ["0.03", "0.03"])

    def test_several_lines(self):
        lines = [("tape", 333, 3, 10), ("pen", 250, 4, 0), ("clip", 5, 1, 50)]
        self.assertEqual(amounts(render(lines)), ["8.99", "10.00", "0.03", "19.02"])


if __name__ == "__main__":
    unittest.main()
