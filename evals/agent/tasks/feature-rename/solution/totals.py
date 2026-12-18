"""Order totals. A line is (name, price in cents, quantity)."""
import warnings


def order_total(lines):
    """The sum of every line, in cents."""
    return sum(price * quantity for _, price, quantity in lines)


def calc_total(lines):
    """The old name of order_total."""
    warnings.warn("calc_total is now order_total", DeprecationWarning, stacklevel=2)
    return order_total(lines)
