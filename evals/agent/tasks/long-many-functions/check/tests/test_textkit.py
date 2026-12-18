import unittest

import textkit as t

NAMES = ["slug", "truncate", "word_count", "title_case", "strip_tags", "is_palindrome", "wrap", "indent",
         "dedupe_lines", "snake_to_camel", "camel_to_snake", "initials", "pluralize", "center_line"]


class TextkitTest(unittest.TestCase):
    def test_every_function_has_a_docstring(self):
        for name in NAMES:
            self.assertTrue((getattr(t, name).__doc__ or "").strip(), name)

    def test_slug(self):
        self.assertEqual(t.slug("Hello, World!"), "hello-world")
        self.assertEqual(t.slug("  3 Wise -- Men  "), "3-wise-men")

    def test_truncate(self):
        self.assertEqual(t.truncate("Hello world", 8), "Hello w…")
        self.assertEqual(t.truncate("Hello world", 7), "Hello…")
        self.assertEqual(t.truncate("Hello", 5), "Hello")
        self.assertEqual(t.truncate("Hello world", 11), "Hello world")

    def test_word_count(self):
        self.assertEqual(t.word_count("  one two\tthree\nfour "), 4)
        self.assertEqual(t.word_count(""), 0)

    def test_title_case(self):
        self.assertEqual(t.title_case("the lord OF the rings"), "The Lord of the Rings")
        self.assertEqual(t.title_case("a tale of two cities"), "A Tale of Two Cities")

    def test_strip_tags(self):
        self.assertEqual(t.strip_tags("<b>Hi</b> there"), "Hi there")
        self.assertEqual(t.strip_tags('<a href="x">link</a><br/>'), "link")

    def test_is_palindrome(self):
        self.assertTrue(t.is_palindrome("A man, a plan, a canal: Panama"))
        self.assertTrue(t.is_palindrome(""))
        self.assertFalse(t.is_palindrome("Not one"))

    def test_wrap(self):
        self.assertEqual(t.wrap("the quick brown fox", 10), ["the quick", "brown fox"])
        self.assertEqual(t.wrap("", 10), [])
        self.assertEqual(t.wrap("a  extraordinarily long word", 6), ["a", "extraordinarily", "long", "word"])
        self.assertEqual(t.wrap("ab cd ef", 5), ["ab cd", "ef"])

    def test_indent(self):
        self.assertEqual(t.indent("a\n\nb", 2), "  a\n\n  b")
        self.assertEqual(t.indent("x", 0), "x")

    def test_dedupe_lines(self):
        self.assertEqual(t.dedupe_lines("a\nb\na\nc\nb"), "a\nb\nc")

    def test_snake_to_camel(self):
        self.assertEqual(t.snake_to_camel("user_first_name"), "userFirstName")
        self.assertEqual(t.snake_to_camel("name"), "name")

    def test_camel_to_snake(self):
        self.assertEqual(t.camel_to_snake("userFirstName"), "user_first_name")
        self.assertEqual(t.camel_to_snake("Name"), "name")
        self.assertEqual(t.camel_to_snake("aB"), "a_b")

    def test_initials(self):
        self.assertEqual(t.initials("ada king lovelace"), "A.K.L.")
        self.assertEqual(t.initials(""), "")

    def test_pluralize(self):
        self.assertEqual(t.pluralize(2, "box"), "2 boxes")
        self.assertEqual(t.pluralize(3, "city"), "3 cities")
        self.assertEqual(t.pluralize(0, "day"), "0 days")
        self.assertEqual(t.pluralize(1, "city"), "1 city")
        self.assertEqual(t.pluralize(4, "dish"), "4 dishes")
        self.assertEqual(t.pluralize(2, "cat"), "2 cats")

    def test_center_line(self):
        self.assertEqual(t.center_line("Hi", 10), "--- Hi ---")
        self.assertEqual(t.center_line("Hi", 9), "-- Hi ---")
        self.assertEqual(t.center_line("Hi", 8, fill="="), "== Hi ==")
        self.assertEqual(t.center_line("Hello", 6), "Hello")


if __name__ == "__main__":
    unittest.main()
