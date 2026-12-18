"""Order totals. A line is (name, price in cents, quantity)."""


def calc_total(lines):
    """The sum of every line, in cents."""
    return sum(price * quantity for _, price, quantity in lines)
