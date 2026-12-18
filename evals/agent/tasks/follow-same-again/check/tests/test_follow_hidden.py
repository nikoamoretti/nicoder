import unittest
from pathlib import Path

import units

HERE = Path(__file__).resolve()


class FollowTest(unittest.TestCase):
    def test_fahrenheit(self):
        self.assertEqual(units.celsius_to_fahrenheit(36.6), 97.9)
        self.assertEqual(units.celsius_to_fahrenheit(-40), -40.0)
        self.assertEqual(units.celsius_to_fahrenheit(37.77), 100.0)

    def test_kelvin(self):
        self.assertEqual(units.celsius_to_kelvin(25.04), 298.2)
        self.assertEqual(units.celsius_to_kelvin(-273.15), 0.0)
        self.assertEqual(units.celsius_to_kelvin(0.06), 273.2)

    def test_each_came_with_a_test(self):
        own = "\n".join(path.read_text() for path in HERE.parent.glob("*.py") if path != HERE)
        self.assertIn("celsius_to_fahrenheit", own)
        self.assertIn("celsius_to_kelvin", own)

    def test_the_old_function_is_still_there(self):
        self.assertEqual(units.km_to_miles(10), 6.2)


if __name__ == "__main__":
    unittest.main()
