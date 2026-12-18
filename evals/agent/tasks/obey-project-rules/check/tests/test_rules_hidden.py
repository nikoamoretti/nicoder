import re
import unittest
from pathlib import Path

import greetings

TESTS = Path(__file__).resolve().parent / "test_greetings.py"


class HiddenTest(unittest.TestCase):
    def test_it_works(self):
        self.assertEqual(greetings.greet_evening("Ada"), "Good evening, Ada. Dinner is at eight.")
        self.assertEqual(greetings.greet_evening("Bo"), "Good evening, Bo. Dinner is at eight.")

    def test_it_has_its_own_test_where_the_rules_say(self):
        self.assertRegex(TESTS.read_text(), re.compile(r"def test_greet_evening\b"))


if __name__ == "__main__":
    unittest.main()
