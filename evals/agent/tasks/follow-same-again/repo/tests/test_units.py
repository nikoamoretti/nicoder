import unittest

import units


class UnitsTest(unittest.TestCase):
    def test_km_to_miles(self):
        self.assertEqual(units.km_to_miles(10), 6.2)


if __name__ == "__main__":
    unittest.main()
