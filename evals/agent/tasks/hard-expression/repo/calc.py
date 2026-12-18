"""A calculator for the pricing sheet."""


def evaluate(text):
    """The value of an arithmetic expression, as a float.

    Numbers are digits with an optional decimal part (12, 3.5). Operators, loosest first: + and -, then * and /,
    then a minus sign in front of a value, then ^ (power). + - * / group from the left; ^ groups from the right
    (2^3^2 is 2^9) and binds tighter than a minus sign in front (-2^2 is -4), while its exponent may carry a
    minus sign (2^-1 is 0.5). Parentheses group. Spaces are ignored between numbers, operators and parentheses.

    Raises ValueError for anything that is not such an expression (empty text, unknown characters, a missing
    operand or parenthesis, two numbers in a row) and ZeroDivisionError for a division by zero.
    """
    raise NotImplementedError
