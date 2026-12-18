import unittest

import greetings


class GreetingsTest(unittest.TestCase):
    def test_greet_morning(self):
        self.assertEqual(greetings.greet_morning("Ada"), "Good morning, Ada. Coffee is ready.")

    def test_greet_evening(self):
        self.assertEqual(greetings.greet_evening("Ada"), "Good evening, Ada. Dinner is at eight.")

    def test_greet_night(self):
        self.assertEqual(greetings.greet_night("Ada"), "Good night, Ada.")


if __name__ == "__main__":
    unittest.main()
