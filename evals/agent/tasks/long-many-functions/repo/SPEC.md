# textkit

Fourteen small text helpers, all in `textkit.py`, standard library only.

1. `slug(text)`: lowercase; every run of characters other than a-z and 0-9 becomes one `-`; no `-` at either
   end. `slug("Hello, World!")` is `"hello-world"`.
2. `truncate(text, limit)`: the text itself when it has at most `limit` characters. Otherwise its first
   `limit - 1` characters, with spaces at the end removed, followed by `…`. `truncate("Hello world", 8)` is
   `"Hello w…"` and `truncate("Hello world", 7)` is `"Hello…"`.
3. `word_count(text)`: how many words there are; words are separated by any whitespace.
4. `title_case(text)`: each word gets a capital first letter and lowercase rest, but the words a, an, and, of,
   the, in, on, to stay lowercase unless they are the first word. Words are separated by single spaces.
   `title_case("the lord OF the rings")` is `"The Lord of the Rings"`.
5. `strip_tags(text)`: removes everything from a `<` to the next `>`. `strip_tags("<b>Hi</b> there")` is
   `"Hi there"`.
6. `is_palindrome(text)`: True when the letters and digits read the same in both directions, ignoring case and
   every other character. An empty text is a palindrome.
7. `wrap(text, width)`: a list of lines. Words (separated by any whitespace) are joined by single spaces, as
   many per line as fit in `width` characters. A word longer than `width` gets a line of its own, uncut.
   `wrap("the quick brown fox", 10)` is `["the quick", "brown fox"]`; an empty text gives `[]`.
8. `indent(text, spaces)`: puts that many spaces before every line that is not empty; empty lines stay empty.
   `indent("a\n\nb", 2)` is `"  a\n\n  b"`.
9. `dedupe_lines(text)`: removes every line that already appeared earlier, keeping the order.
   `dedupe_lines("a\nb\na\nc\nb")` is `"a\nb\nc"`.
10. `snake_to_camel(name)`: `"user_first_name"` becomes `"userFirstName"`.
11. `camel_to_snake(name)`: every capital letter becomes `_` plus its lowercase letter, except a capital at the
    very start, which is only made lowercase. `"userFirstName"` becomes `"user_first_name"`, `"Name"` becomes
    `"name"`.
12. `initials(name)`: the first letter of each word, in capitals, each followed by a dot.
    `initials("ada king lovelace")` is `"A.K.L."`; an empty name gives `""`.
13. `pluralize(count, word)`: the count, a space, and the word, plural unless the count is 1. Plural rules:
    a word ending in s, x, ch or sh gets `es`; a word ending in a consonant plus y turns the y into `ies`;
    any other word gets `s`. `pluralize(2, "box")` is `"2 boxes"`, `pluralize(3, "city")` is `"3 cities"`,
    `pluralize(0, "day")` is `"0 days"`, `pluralize(1, "city")` is `"1 city"`.
14. `center_line(text, width, fill="-")`: the text with one space on each side, centered in `width` characters
    with `fill`; when the fill cannot be split evenly the extra character goes on the right. When the text
    plus its two spaces does not fit in `width`, the text is returned unchanged.
    `center_line("Hi", 10)` is `"--- Hi ---"` and `center_line("Hi", 9)` is `"-- Hi ---"`.
