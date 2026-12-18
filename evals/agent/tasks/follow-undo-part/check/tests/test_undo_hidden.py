import unittest
from datetime import date
from pathlib import Path

import dates

HERE = Path(__file__).resolve()


class UndoTest(unittest.TestCase):
    def test_next_business_day(self):
        self.assertEqual(dates.next_business_day(date(2026, 12, 14)), date(2026, 12, 15))  # Monday
        self.assertEqual(dates.next_business_day(date(2026, 12, 18)), date(2026, 12, 21))  # Friday
        self.assertEqual(dates.next_business_day(date(2026, 12, 19)), date(2026, 12, 21))  # Saturday
        self.assertEqual(dates.next_business_day(date(2026, 12, 20)), date(2026, 12, 21))  # Sunday

    def test_is_weekend_is_gone(self):
        self.assertFalse(hasattr(dates, "is_weekend"))
        own = "\n".join(path.read_text() for path in HERE.parent.glob("*.py") if path != HERE)
        self.assertNotIn("is_weekend", own)
        self.assertIn("next_business_day", own)

    def test_the_old_function_is_still_there(self):
        self.assertEqual(dates.days_between(date(2026, 1, 1), date(2026, 1, 31)), 30)


if __name__ == "__main__":
    unittest.main()
