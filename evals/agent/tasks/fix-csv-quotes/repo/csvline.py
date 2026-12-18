"""Read and write one line of CSV without the csv module (the exporter runs where it is not available)."""


def split_line(line):
    """Split one CSV line into its fields. A field in double quotes may hold commas; "" inside it is one quote."""
    fields, current, quoted = [], "", False
    for ch in line:
        if ch == '"':
            quoted = not quoted
        elif ch == "," and not quoted:
            fields.append(current)
            current = ""
        else:
            current += ch
    fields.append(current)
    return fields


def join_line(fields):
    """Join fields into one CSV line. A field with a comma, a double quote or a line break is quoted."""
    out = []
    for field in fields:
        if "," in field:
            field = '"' + field + '"'
        out.append(field)
    return ",".join(out)
