"""Read and write one line of CSV without the csv module (the exporter runs where it is not available)."""


def split_line(line):
    """Split one CSV line into its fields. A field in double quotes may hold commas; "" inside it is one quote."""
    fields, current, quoted = [], "", False
    index = 0
    while index < len(line):
        ch = line[index]
        if quoted:
            if ch == '"' and line[index + 1:index + 2] == '"':
                current += '"'
                index += 1
            elif ch == '"':
                quoted = False
            else:
                current += ch
        elif ch == '"':
            quoted = True
        elif ch == ",":
            fields.append(current)
            current = ""
        else:
            current += ch
        index += 1
    fields.append(current)
    return fields


def join_line(fields):
    """Join fields into one CSV line. A field with a comma, a double quote or a line break is quoted."""
    out = []
    for field in fields:
        if any(ch in field for ch in ',"\n\r'):
            field = '"' + field.replace('"', '""') + '"'
        out.append(field)
    return ",".join(out)
