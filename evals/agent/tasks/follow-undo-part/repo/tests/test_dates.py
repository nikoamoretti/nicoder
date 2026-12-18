import unittest
from datetime import date

import dates


class DatesTest(unittest.TestCase):
    def test_days_between(self):
        self.assertEqual(dates.days_between(date(2026, 1, 1), date(2026, 1, 31)), 30)


if __name__ == "__main__":
    unittest.main()
