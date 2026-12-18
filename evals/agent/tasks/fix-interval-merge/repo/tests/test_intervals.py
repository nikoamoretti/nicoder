import unittest

from intervals import merge


class MergeTest(unittest.TestCase):
    def test_nothing(self):
        self.assertEqual(merge([]), [])

    def test_apart(self):
        self.assertEqual(merge([(1, 2), (4, 5)]), [(1, 2), (4, 5)])

    def test_overlap(self):
        self.assertEqual(merge([(1, 3), (2, 5)]), [(1, 5)])

    def test_touching(self):
        self.assertEqual(merge([(1, 2), (2, 3)]), [(1, 3)])

    def test_unsorted(self):
        self.assertEqual(merge([(8, 9), (1, 4), (3, 5)]), [(1, 5), (8, 9)])

    def test_nested(self):
        self.assertEqual(merge([(1, 10), (2, 3), (4, 5)]), [(1, 10)])

    def test_input_is_left_alone(self):
        ranges = [(5, 6), (1, 2)]
        merge(ranges)
        self.assertEqual(ranges, [(5, 6), (1, 2)])


if __name__ == "__main__":
    unittest.main()
