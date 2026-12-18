import unittest

import units


class UnitsTest(unittest.TestCase):
    def test_km_to_miles(self):
        self.assertEqual(units.km_to_miles(10), 6.2)

    def test_celsius_to_fahrenheit(self):
        self.assertEqual(units.celsius_to_fahrenheit(100), 212.0)

    def test_celsius_to_kelvin(self):
        self.assertEqual(units.celsius_to_kelvin(-273.15), 0.0)


if __name__ == "__main__":
    unittest.main()
