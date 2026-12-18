"""Count the words of a text."""
import string
import sys
from collections import Counter


def count_words(text):
    """Each word and how often it appears, ignoring capitals and the punctuation around words."""
    words = (word.strip(string.punctuation).lower() for word in text.split())
    return dict(Counter(word for word in words if word))


def main(argv):
    with open(argv[0], encoding="utf-8") as handle:
        counts = Counter(count_words(handle.read()))
    for word, n in counts.most_common(5):
        print(f"{word}: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
