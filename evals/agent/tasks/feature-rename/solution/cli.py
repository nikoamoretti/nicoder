"""python3 cli.py NAME:PRICE:QUANTITY ... prints the total."""
import sys

from totals import order_total


def main(argv):
    lines = [(name, int(price), int(quantity)) for name, price, quantity in (arg.split(":") for arg in argv)]
    print(order_total(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
