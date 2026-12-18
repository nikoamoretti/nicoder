import unittest

from textkit import core


class FirstFour(unittest.TestCase):
    def test_slugify(self):
        self.assertEqual(core.slugify("  Hello, World!  "), "hello-world")
        self.assertEqual(core.slugify("A--B__c 9"), "a-b-c-9")
        self.assertEqual(core.slugify("!!!"), "untitled")

    def test_wrap(self):
        self.assertEqual(core.wrap("the quick brown fox", 9), ["the quick", "brown fox"])
        self.assertEqual(core.wrap("a extraordinarily b", 5), ["a", "extraordinarily", "b"])
        self.assertEqual(core.wrap("   ", 10), [])

    def test_initials(self):
        self.assertEqual(core.initials("ada lovelace"), "A.L.")
        self.assertEqual(core.initials("Ludwig VAN Beethoven"), "L.B.")
        self.assertEqual(core.initials("Charles de Gaulle"), "C.G.")

    def test_count_words(self):
        self.assertEqual(core.count_words("It's here. it's HERE, 42 times"), {"it's": 2, "here": 2, "times": 1})


class OtherFour(unittest.TestCase):
    def test_truncate(self):
        self.assertEqual(core.truncate("short", 5), "short")
        self.assertEqual(core.truncate("hello world", 7), "hello…")
        self.assertEqual(core.truncate("abcdef", 1), "…")
        with self.assertRaisesRegex(ValueError, "^limit must be at least 1$"):
            core.truncate("abc", 0)

    def test_mask(self):
        self.assertEqual(core.mask("4111 1111 1111 1234"), "#### #### #### 1234")
        self.assertEqual(core.mask("secret", keep=2, char="*"), "****et")
        self.assertEqual(core.mask("abcd"), "abcd")
        self.assertEqual(core.mask("ab cd", keep=0), "## ##")
        with self.assertRaisesRegex(ValueError, "^keep must be 0 or more$"):
            core.mask("abc", keep=-1)

    def test_table(self):
        rows = [["apple", "5", "x1"], ["fig", "120", "22"], ["melon", "7", "3"]]
        self.assertEqual(core.table(rows), ["apple |   5 | x1", "fig   | 120 | 22", "melon |   7 | 3"])
        self.assertEqual(core.table([["a", "bb"], ["ccc", "d"]]), ["a   | bb", "ccc | d"])
        self.assertEqual(core.table([]), [])

    def test_ordinal(self):
        got = [core.ordinal(n) for n in (0, 1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 102, 111, 112, 113, 1001)]
        self.assertEqual(got, ["0th", "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "23rd",
                               "102nd", "111th", "112th", "113th", "1001st"])
        with self.assertRaisesRegex(ValueError, "^n must be 0 or more$"):
            core.ordinal(-1)


if __name__ == "__main__":
    unittest.main()
