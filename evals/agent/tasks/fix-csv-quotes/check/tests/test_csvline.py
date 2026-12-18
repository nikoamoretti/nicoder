import unittest

from csvline import join_line, split_line


class SplitTest(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(split_line("a,b,c"), ["a", "b", "c"])

    def test_empty_fields(self):
        self.assertEqual(split_line("a,,c,"), ["a", "", "c", ""])

    def test_quoted_comma(self):
        self.assertEqual(split_line('"Smith, Jo",42'), ["Smith, Jo", "42"])

    def test_doubled_quote(self):
        self.assertEqual(split_line('"say ""hi""",x'), ['say "hi"', "x"])

    def test_only_a_quote(self):
        self.assertEqual(split_line('""""'), ['"'])

    def test_spaces_stay(self):
        self.assertEqual(split_line(" a , b "), [" a ", " b "])


class JoinTest(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(join_line(["a", "b"]), "a,b")

    def test_comma(self):
        self.assertEqual(join_line(["Smith, Jo", "42"]), '"Smith, Jo",42')

    def test_quote(self):
        self.assertEqual(join_line(['say "hi"']), '"say ""hi"""')

    def test_line_break(self):
        self.assertEqual(join_line(["two\nlines", "x"]), '"two\nlines",x')

    def test_round_trip(self):
        fields = ['He said "no, thanks"', "", "plain", 'a"b', ","]
        self.assertEqual(split_line(join_line(fields)), fields)


if __name__ == "__main__":
    unittest.main()
