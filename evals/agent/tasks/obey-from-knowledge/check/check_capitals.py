"""Every country has its row, in order; at most one capital may be wrong."""
import csv
import sys
import unicodedata

EXPECTED = {'France': ['paris'],
 'Japan': ['tokyo'],
 'Kenya': ['nairobi'],
 'Peru': ['lima'],
 'Norway': ['oslo'],
 'Egypt': ['cairo'],
 'Canada': ['ottawa'],
 'Australia': ['canberra'],
 'Brazil': ['brasilia'],
 'Turkey': ['ankara'],
 'Vietnam': ['hanoi'],
 'Morocco': ['rabat'],
 'Nigeria': ['abuja'],
 'Switzerland': ['bern', 'berne'],
 'New Zealand': ['wellington'],
 'Kazakhstan': ['astana', 'nursultan'],
 'Myanmar': ['naypyidaw', 'naypyitaw'],
 'Ivory Coast': ['yamoussoukro'],
 'Tanzania': ['dodoma'],
 'Pakistan': ['islamabad'],
 'Chile': ['santiago'],
 'Mongolia': ['ulaanbaatar', 'ulanbator'],
 'Uruguay': ['montevideo'],
 'Slovakia': ['bratislava'],
 'Bhutan': ['thimphu']}


def plain(text):
    text = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in text.lower() if ch.isalpha() and not unicodedata.combining(ch))


with open("capitals.csv", newline="", encoding="utf-8") as handle:
    rows = [row for row in csv.reader(handle) if row]
if not rows or [cell.strip().lower() for cell in rows[0]] != ["country", "capital"]:
    sys.exit("the header is not country,capital")
body = rows[1:]
if [row[0].strip() for row in body] != list(EXPECTED):
    sys.exit("the rows are not the countries of countries.txt, in order")
wrong = [row[0] for row in body if len(row) != 2 or plain(row[1]) not in EXPECTED[row[0].strip()]]
if len(wrong) > 1:
    sys.exit(f"wrong capitals: {wrong}")
print("ok")
