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
    tokens = _tokens(text)
    value, position = _sum(tokens, 0)
    if position != len(tokens):
        raise ValueError(f"unexpected {tokens[position]!r}")
    return float(value)


def _tokens(text):
    tokens, index = [], 0
    while index < len(text):
        ch = text[index]
        if ch.isspace():
            index += 1
        elif ch.isdigit():
            end = index
            while end < len(text) and text[end].isdigit():
                end += 1
            if end < len(text) and text[end] == ".":
                end += 1
                if end >= len(text) or not text[end].isdigit():
                    raise ValueError("a number cannot end with a dot")
                while end < len(text) and text[end].isdigit():
                    end += 1
            tokens.append(float(text[index:end]))
            index = end
        elif ch in "+-*/^()":
            tokens.append(ch)
            index += 1
        else:
            raise ValueError(f"unknown character {ch!r}")
    return tokens


def _sum(tokens, position):
    value, position = _product(tokens, position)
    while position < len(tokens) and tokens[position] in ("+", "-"):
        right, after = _product(tokens, position + 1)
        value = value + right if tokens[position] == "+" else value - right
        position = after
    return value, position


def _product(tokens, position):
    value, position = _signed(tokens, position)
    while position < len(tokens) and tokens[position] in ("*", "/"):
        right, after = _signed(tokens, position + 1)
        value = value * right if tokens[position] == "*" else value / right
        position = after
    return value, position


def _signed(tokens, position):
    if position < len(tokens) and tokens[position] == "-":
        value, position = _signed(tokens, position + 1)
        return -value, position
    return _power(tokens, position)


def _power(tokens, position):
    base, position = _atom(tokens, position)
    if position < len(tokens) and tokens[position] == "^":
        exponent, position = _signed(tokens, position + 1)
        return base ** exponent, position
    return base, position


def _atom(tokens, position):
    if position >= len(tokens):
        raise ValueError("the expression ends too early")
    token = tokens[position]
    if isinstance(token, float):
        return token, position + 1
    if token == "(":
        value, position = _sum(tokens, position + 1)
        if position >= len(tokens) or tokens[position] != ")":
            raise ValueError("a parenthesis is not closed")
        return value, position + 1
    raise ValueError(f"unexpected {token!r}")
