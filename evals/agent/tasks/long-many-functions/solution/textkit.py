"""Fourteen small text helpers (see SPEC.md)."""
import re

SMALL_WORDS = {"a", "an", "and", "of", "the", "in", "on", "to"}


def slug(text):
    """Lowercase words joined by single dashes."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def truncate(text, limit):
    """The text cut to `limit` characters, ending in an ellipsis when it was cut."""
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip(" ") + "…"


def word_count(text):
    """How many whitespace-separated words the text has."""
    return len(text.split())


def title_case(text):
    """Capitalised words, with small words left lowercase unless first."""
    words = []
    for index, word in enumerate(text.split(" ")):
        lower = word.lower()
        words.append(lower if index and lower in SMALL_WORDS else lower[:1].upper() + lower[1:])
    return " ".join(words)


def strip_tags(text):
    """The text without anything between < and >."""
    return re.sub(r"<[^>]*>", "", text)


def is_palindrome(text):
    """Whether the letters and digits read the same both ways."""
    kept = [ch.lower() for ch in text if ch.isalnum()]
    return kept == kept[::-1]


def wrap(text, width):
    """The words of the text as lines of at most `width` characters."""
    lines, current = [], ""
    for word in text.split():
        if current and len(current) + 1 + len(word) > width:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}" if current else word
    return lines + [current] if current else lines


def indent(text, spaces):
    """Every non-empty line moved right by that many spaces."""
    return "\n".join(" " * spaces + line if line else line for line in text.split("\n"))


def dedupe_lines(text):
    """The lines of the text without repeats, in order."""
    seen, kept = set(), []
    for line in text.split("\n"):
        if line not in seen:
            seen.add(line)
            kept.append(line)
    return "\n".join(kept)


def snake_to_camel(name):
    """user_first_name -> userFirstName."""
    first, *rest = name.split("_")
    return first + "".join(part[:1].upper() + part[1:] for part in rest)


def camel_to_snake(name):
    """userFirstName -> user_first_name."""
    out = ""
    for index, ch in enumerate(name):
        out += ("_" if index and ch.isupper() else "") + ch.lower()
    return out


def initials(name):
    """The first letter of each word, capital, each followed by a dot."""
    return "".join(word[0].upper() + "." for word in name.split())


def pluralize(count, word):
    """The count and the word, plural unless the count is 1."""
    if count == 1:
        return f"{count} {word}"
    if word.endswith(("s", "x", "ch", "sh")):
        return f"{count} {word}es"
    if word.endswith("y") and len(word) > 1 and word[-2] not in "aeiou":
        return f"{count} {word[:-1]}ies"
    return f"{count} {word}s"


def center_line(text, width, fill="-"):
    """The text centered in a line of fill characters."""
    room = width - len(text) - 2
    if room <= 0:
        return text
    left = room // 2
    return f"{fill * left} {text} {fill * (room - left)}"
