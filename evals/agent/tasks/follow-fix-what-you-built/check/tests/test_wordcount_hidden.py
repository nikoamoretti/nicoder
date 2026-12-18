import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import wordcount

ROOT = Path(__file__).resolve().parent.parent


def cli(text):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "in.txt"
        path.write_text(text, encoding="utf-8")
        done = subprocess.run([sys.executable, "wordcount.py", str(path)], cwd=ROOT, capture_output=True, text=True)
        return done.returncode, done.stdout.strip().splitlines()


class WordcountTest(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(dict(wordcount.count_words("one two two")), {"one": 1, "two": 2})

    def test_nothing(self):
        self.assertEqual(dict(wordcount.count_words("")), {})

    def test_capitals_and_punctuation_do_not_matter(self):
        self.assertEqual(dict(wordcount.count_words("Hello, hello! World.")), {"hello": 2, "world": 1})
        self.assertEqual(dict(wordcount.count_words('"Stop," she said. STOP')), {"stop": 2, "she": 1, "said": 1})

    def test_cli_prints_the_most_common_first(self):
        self.assertEqual(cli("b a. A, a b; c"), (0, ["a: 3", "b: 2", "c: 1"]))

    def test_cli_prints_five(self):
        text = " ".join(word for count, word in enumerate("f e d c b a".split(), start=1) for _ in range(count))
        self.assertEqual(cli(text), (0, ["a: 6", "b: 5", "c: 4", "d: 3", "e: 2"]))


if __name__ == "__main__":
    unittest.main()
