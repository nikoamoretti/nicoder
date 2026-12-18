import unittest

from backoff import delays


class DelaysTest(unittest.TestCase):
    def test_doubles(self):
        self.assertEqual(list(delays(3)), [0.5, 1.0, 2.0])

    def test_none(self):
        self.assertEqual(list(delays(0)), [])


if __name__ == "__main__":
    unittest.main()
