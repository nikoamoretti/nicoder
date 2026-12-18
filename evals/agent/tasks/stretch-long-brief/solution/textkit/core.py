"""Small text helpers."""
import re

SKIPPED = {"van", "von", "de", "der"}


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "untitled"


def wrap(text, width):
    lines, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}" if line else word
    return lines + [line] if line else lines


def initials(name):
    return "".join(word[0].upper() + "." for word in name.split() if word.lower() not in SKIPPED)


def count_words(text):
    counts = {}
    for word in re.findall(r"[A-Za-z']+", text):
        counts[word.lower()] = counts.get(word.lower(), 0) + 1
    return counts


def truncate(text, limit):
    if limit < 1:
        raise ValueError("limit must be at least 1")
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def mask(text, keep=4, char="#"):
    if keep < 0:
        raise ValueError("keep must be 0 or more")
    if len(text) <= keep:
        return text
    cut = len(text) - keep
    return "".join(" " if c == " " else char for c in text[:cut]) + text[cut:]


def table(rows):
    if not rows:
        return []
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    numeric = [all(row[i].isdigit() for row in rows) for i in range(len(rows[0]))]
    lines = []
    for row in rows:
        cells = [cell.rjust(widths[i]) if numeric[i] else cell.ljust(widths[i]) for i, cell in enumerate(row)]
        lines.append(" | ".join(cells).rstrip())
    return lines


def ordinal(n):
    if n < 0:
        raise ValueError("n must be 0 or more")
    if n % 100 in (11, 12, 13):
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"
