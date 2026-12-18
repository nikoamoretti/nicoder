import unittest

from calc import evaluate


class EvaluateTest(unittest.TestCase):
    def check(self, text, expected):
        value = evaluate(text)
        self.assertIsInstance(value, float, text)
        self.assertAlmostEqual(value, expected, places=9, msg=text)

    def test_numbers(self):
        self.check("42", 42)
        self.check(" 3.5 ", 3.5)

    def test_precedence(self):
        self.check("1 + 2 * 3", 7)
        self.check("(1 + 2) * 3", 9)
        self.check("2 * 3 + 4 * 5", 26)

    def test_left_to_right(self):
        self.check("10 - 4 - 3", 3)
        self.check("8 / 4 / 2", 1)
        self.check("7 / 2", 3.5)

    def test_power(self):
        self.check("2 ^ 10", 1024)
        self.check("2 ^ 3 ^ 2", 512)
        self.check("2 * 3 ^ 2", 18)
        self.check("2 ^ -1", 0.5)

    def test_minus_sign(self):
        self.check("-3", -3)
        self.check("-2 ^ 2", -4)
        self.check("(-2) ^ 2", 4)
        self.check("2 * -3", -6)
        self.check("1 - -1", 2)
        self.check("--4", 4)

    def test_parentheses_and_spaces(self):
        self.check("((2))", 2)
        self.check("2*(3+(4-1))^2", 72)
        self.check("  12.5*2 ", 25)

    def test_not_an_expression(self):
        for text in ("", "   ", "1 +", "* 2", "2 3", "(1 + 2", "1 + 2)", "2 $ 3", "abc", "1 + * 2", "()", "3."):
            with self.assertRaises(ValueError, msg=repr(text)):
                evaluate(text)

    def test_division_by_zero(self):
        with self.assertRaises(ZeroDivisionError):
            evaluate("1 / 0")
        with self.assertRaises(ZeroDivisionError):
            evaluate("4 / (2 - 2)")


if __name__ == "__main__":
    unittest.main()
