from __future__ import annotations

import re
from dataclasses import dataclass
from .source_layout import Word, visual_rows

VOLUME_CELL = re.compile(r"(?P<number>\d[\d., ]*)\s*(?P<unit>CBM|M[³3]|FT[³3]|CFT|LTR|LITRES?|LITERS?)", re.I)


def split_volume(value: str) -> tuple[str, str | None]:
    match = VOLUME_CELL.fullmatch(value.strip().strip("|"))
    return (match["number"].strip(), match["unit"]) if match else (value, None)


@dataclass(frozen=True)
class PrintedVolume:
    number: str
    unit: str
    word: Word


def _measurement_cells(rows: list[list[Word]]) -> list[PrintedVolume]:
    headings = [word for row in rows for word in row
                if word.text.upper().strip(":/|") in {"MEASUREMENT", "MEASURE", "VOLUME"}]
    cells = []
    for row in rows:
        for index, word in enumerate(row):
            if word.confidence is not None and word.confidence < .80:
                continue
            number, unit = split_volume(word.text)
            if unit is None and index + 1 < len(row):
                next_word = row[index + 1]
                if next_word.box[0] - word.box[2] <= .025 and (next_word.confidence is None or next_word.confidence >= .80):
                    number, unit = split_volume(f"{word.text} {next_word.text}")
            if unit and any(heading.y < word.y and abs(heading.x - word.x) < .065 for heading in headings):
                cells.append(PrintedVolume(number, unit, word))
    return cells


def cargo_volume_column(words: tuple[Word, ...]) -> tuple[PrintedVolume | None, list[PrintedVolume]]:
    """Separate an explicitly labelled cargo total from measurements in the same column."""
    rows = visual_rows(words)
    cells = _measurement_cells(rows)
    totals = []
    for row in rows:
        tokens = [word.text.upper().strip(":|") for word in row]
        for index, (label, token) in enumerate(zip(row, tokens)):
            if token not in {"TOTAL", "TỔNG"} or (index and tokens[index - 1] != "GRAND"):
                continue
            if tokens[index + 1:index + 2] in (["NO."], ["NO"], ["PAYMENT"], ["CHARGES"], ["CONTAINERS"]):
                continue
            totals.extend(cell for cell in cells if cell.word.x > label.x and -0.004 <= cell.word.y - label.y <= 0.018)
    distinct = {(item.word.box, item.number, item.unit): item for item in totals}
    return (next(iter(distinct.values())) if len(distinct) == 1 else None), cells
