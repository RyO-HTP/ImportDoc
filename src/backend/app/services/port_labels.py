from __future__ import annotations

from .source_layout import Word

PORT_LABELS = {
    ("PORT", "OF", "LOADING"): "transport.loading_port",
    ("POL",): "transport.loading_port",
    ("P.O.L",): "transport.loading_port",
    ("PORT", "OF", "DISCHARGE"): "transport.discharge_port",
    ("POD",): "transport.discharge_port",
    ("P.O.D",): "transport.discharge_port",
    ("PORT", "OF", "DESTINATION"): "transport.destination_port",
    ("PORT", "OF", "DELIVERY"): "transport.delivery_place",
    ("PLACE", "OF", "DELIVERY"): "transport.delivery_place",
}
PORT_KEYS = frozenset(PORT_LABELS.values())
TRANSPORT_PORT_TYPES = frozenset({"TRANSPORT_DOCUMENT", "ARRIVAL_NOTICE", "DELIVERY_ORDER", "CARGO_MANIFEST"})
_PORT_COLUMNS = {label: PORT_LABELS[label] for label in (("PORT", "OF", "LOADING"), ("PORT", "OF", "DISCHARGE"))}
_NON_VALUES = {"CNTR", "CONTAINER", "VESSEL", "VOYAGE", "WEIGHT", "PACKAGE", "ETA", "ETD", "MARKS", "N/A"}


def read_route_to(lines: list[list[Word]]) -> list[Word]:
    """Keep a printed From/To route without assigning a discharge role to To."""
    matches = []
    for line in lines:
        tokens = [word.text.upper() for word in line]
        if not tokens or tokens[0] != "FROM:" or "TO:" not in tokens:
            continue
        value = [word for word in line[tokens.index("TO:") + 1:] if any(char.isalnum() for char in word.text)]
        if value and value[-1].text.upper().strip(".,") == "PORT":
            matches.append(value)
    return matches[0] if len(matches) == 1 else []


def read_labeled_ports(lines: list[list[Word]]) -> dict[str, list[Word]]:
    """Read named port labels on a single line and keep the printed role."""
    candidates: dict[str, list[list[Word]]] = {}
    for line in lines:
        tokens = [word.text.upper().rstrip(".:|") for word in line]
        matches = []
        for start in range(len(line)):
            for title, key in PORT_LABELS.items():
                end = start + len(title)
                if tuple(tokens[start:end]) != title or end >= len(line):
                    continue
                if line[end].text == ":":
                    value_start = end + 1
                elif line[end - 1].text.endswith(":"):
                    value_start = end
                else:
                    continue
                matches.append((start, value_start, key))
        if not matches or matches[0][0] != 0:
            continue
        for index, (_, value_start, key) in enumerate(matches):
            value_end = matches[index + 1][0] if index + 1 < len(matches) else len(line)
            value = line[value_start:value_end]
            if value and any(char.isalpha() for word in value for char in word.text):
                candidates.setdefault(key, []).append(value)
    return {key: values[0] for key, values in candidates.items() if len(values) == 1}


def read_commercial_ports(words: tuple[Word, ...], lines: list[list[Word]]) -> dict[str, list[Word]]:
    """Read explicit labels, including a skewed two-row POL/POD block with a lost colon."""
    ports = read_labeled_ports(lines)
    headings = {label[-1]: key for label, key in _PORT_COLUMNS.items()}
    # A commercial form can put the values far to the right of the labels.
    # Follow the printed baseline of each PORT OF ... label in original PDF coordinates.
    ordered = sorted(words, key=lambda word: word.x)
    pairs = []
    for first in ordered:
        if first.text.upper() != "PORT":
            continue
        label = [w for w in ordered if first.x < w.x and first.box[2] - .003 <= w.box[0] < first.box[2] + .08
                 and abs(w.y - first.y) <= .009]
        if len(label) < 2 or label[0].text.upper() != "OF":
            continue
        last = label[1]
        key = headings.get(last.text.upper().rstrip(":"))
        if not key or last.box[0] - label[0].box[2] > .025:
            continue
        slope = (last.y - first.y) / (last.x - first.x)
        if abs(slope) > .055:
            continue
        aligned = [w for w in ordered if w.box[0] >= last.box[2] - .002
                   and abs(w.y - (last.y + slope * (w.x - last.x))) <= .0065]
        value = [w for w in aligned if w.text.strip(":|")]
        if not value or value[0].box[0] - last.box[2] < .025:
            continue
        tokens = [w.text.upper().strip(":|.") for w in value]
        if (not any(ch.isalpha() for ch in tokens[0]) or tokens[0] in _NON_VALUES
                or any(tuple(tokens[i:i+len(title)]) == title for i in range(len(tokens)) for title in PORT_LABELS)
                or any(b.box[0] - a.box[2] > .045 for a, b in zip(value, value[1:]))):
            continue
        pairs.append((key, first, value))
    # A commercial invoice can print a single loading port alongside a
    # separate final-destination column on the same row.
    for line in lines:
        tokens = [word.text.upper().rstrip(":.") for word in line]
        for i in range(len(line) - 3):
            if tuple(tokens[i:i + 3]) != ("PORT", "OF", "LOADING"):
                continue
            heading = line[i:i + 3]
            value = []
            for word in line[i + 3:]:
                if not value and word.box[0] - heading[-1].box[2] < .025:
                    break
                if value and word.box[0] - value[-1].box[2] > .045:
                    break
                value.append(word)
            if value and value[0].text.upper().strip(":") not in _NON_VALUES:
                if any(w.confidence is not None and w.confidence < .8 for w in heading + value):
                    continue
                ports.setdefault("transport.loading_port", value)
    # Require both labels with the same label and value columns; a lone table
    # header or another column's text does not establish a label/value layout.
    if len(pairs) == 2:
        (a, la, va), (b, lb, vb) = pairs
        if (a != b and abs(la.x - lb.x) < .02 and .006 < abs(la.y - lb.y) < .07
                and abs(va[0].box[0] - vb[0].box[0]) < .025):
            ports.update({a: va, b: vb})
    return ports


def read_transport_ports(lines: list[list[Word]]) -> dict[str, list[Word]]:
    """Read explicit POL/POD labels, including values immediately below a table heading."""
    inline = read_labeled_ports(lines)
    candidates: dict[str, list[list[Word]]] = {}
    for row_index, row in enumerate(lines):
        row = [word for word in row if any(char.isalnum() for char in word.text)]
        tokens = [word.text.strip("|:.").upper() for word in row]
        for start in range(len(row) - 2):
            key = _PORT_COLUMNS.get(tuple(tokens[start:start + 3]))
            if key is None:
                continue
            heading = row[start:start + 3]
            if key in inline and heading[-1].text.endswith(":"):
                continue
            if any(right.box[0] - left.box[2] > .025 for left, right in zip(heading, heading[1:])):
                continue
            x = heading[0].box[0]
            boundary = row[start + 3].box[0] if start + 3 < len(row) else 1.0
            for following in lines[row_index + 1:]:
                if following[0].y - heading[0].y > .028:
                    break
                column = [word for word in following if x - .015 <= word.box[0] < boundary - .01
                          and any(char.isalnum() for char in word.text)]
                if not column:
                    continue
                start_words = tuple(word.text.upper().strip(".:|") for word in column[:3])
                if abs(column[0].box[0] - x) > .025 or start_words[0] in _NON_VALUES or start_words in PORT_LABELS:
                    break
                value = column[:1]
                for word in column[1:]:
                    if word.box[0] - value[-1].box[2] > .035:
                        break
                    value.append(word)
                if any(char.isalpha() for word in value for char in word.text):
                    candidates.setdefault(key, []).append(value)
                break
    for key, values in candidates.items():
        if key in inline:
            values.append(inline[key])
        if len({" ".join(word.text for word in value).casefold() for value in values}) == 1:
            inline[key] = values[0]
        else:
            inline.pop(key, None)
    return {key: words for key, words in inline.items() if key in _PORT_COLUMNS.values()}
