from __future__ import annotations

import re
from dataclasses import dataclass, replace

from .normalize import infer_trade_locale, parse_trade_decimal
from .source_layout import Word, bounds, visual_rows


TABLE_TITLE = re.compile(
    r"^(?:\d+(?:\.\d+)*[.)]?\s*)?"
    r"(?:DESCRIPTION(?: OF GOODS?)?\s*[-–/&]+\s*QUANTITY\s*[-–/&]+\s*(?:UNIT )?PRICE|"
    r"MÔ TẢ\s*[-–/&]+\s*SỐ LƯỢNG\s*[-–/&]+\s*(?:ĐƠN )?GIÁ)\s*:?$",
    re.IGNORECASE,
)


def commercial_table_headings(words: tuple[Word, ...]) -> list[tuple[str, list[float]]]:
    headings = []
    for row in visual_rows(words):
        title = " ".join(word.text for word in row)
        if TABLE_TITLE.fullmatch(title):
            headings.append((title, bounds(row)))
    return headings


@dataclass(frozen=True)
class ContractTable:
    lines: tuple[dict[str, Word], ...]
    totals: dict[str, Word]
    locale: str | None


def _token(word: Word) -> str:
    return word.text.strip("() :").upper()


def _printed(word: Word) -> Word:
    return replace(word, text=word.text.strip("() /:"))


def read_contract_table(words: tuple[Word, ...]) -> ContractTable | None:
    """Read the quantity columns and the explicitly printed price basis."""
    rows = visual_rows(words)
    candidates = []
    for index, row in enumerate(rows):
        units = {_token(word): word for word in row if _token(word) in {"PCS", "M3", "M³"}}
        if "PCS" in units and ("M3" in units or "M³" in units):
            candidates.append((index, units["PCS"], units.get("M3") or units["M³"]))
    if len(candidates) != 1:
        return None
    index, pieces_unit, volume_unit = candidates[0]
    above = [word for row in rows[:index] for word in row if pieces_unit.y - 0.05 <= word.y < pieces_unit.y]
    price = next((word for word in above if "PRICE" in _token(word) and word.x > volume_unit.x), None)
    amount = next((word for word in above if _token(word) in {"AMOUNT", "TOTAL AMOUNT"} and price and word.x > price.x), None)
    price_basis = next((word for word in above if re.search(r"/\s*M[3³]$", _token(word)) and price
                        and abs(word.x - price.x) < 0.08), None)
    if not price or not amount or not price_basis or pieces_unit.x >= volume_unit.x:
        return None
    money = [word for word in rows[index] if re.fullmatch(r"[A-Z]{3}", _token(word)) and word.x > volume_unit.x + .035]
    if len(money) != 2 or _token(money[0]) != _token(money[1]):
        return None

    axes = [pieces_unit.x, volume_unit.x, (price.x + money[0].x) / 2, amount.x]
    if axes != sorted(set(axes)):
        return None
    boundaries = [axes[0] - (axes[1] - axes[0]) / 2,
                  *((left + right) / 2 for left, right in zip(axes, axes[1:])),
                  min(1.0, axes[-1] + (axes[-1] - axes[-2]) / 2)]
    total_labels = [word for row in rows[index + 1:] for word in row if _token(word) == "TOTAL" and word.x < boundaries[0]]
    if not total_labels:
        return None
    total_label = total_labels[0]
    numbers = [word for row in rows[index + 1:] for word in row
               if boundaries[0] <= word.x < boundaries[-1] and word.y <= total_label.y + .012
               and re.fullmatch(r"\d[\d.,]*", word.text)]
    locale = infer_trade_locale(word.text for word in numbers)
    numbers = [word for word in numbers if parse_trade_decimal(word.text, locale) is not None]

    def cell(column: int, y: float) -> Word | None:
        matches = [word for word in numbers if boundaries[column] <= word.x < boundaries[column + 1] and abs(word.y - y) <= .012]
        return matches[0] if len(matches) == 1 else None

    detail = []
    for anchor in numbers:
        if anchor.x < boundaries[3] or anchor.y >= total_label.y - .012:
            continue
        quantity, volume, unit_price = (cell(col, anchor.y) for col in range(3))
        if not quantity or not volume or not unit_price:
            return None
        detail.append({
            "line.quantity": quantity, "line.unit": _printed(pieces_unit), "line.volume": volume,
            "line.volume_unit": _printed(volume_unit), "line.unit_price": unit_price,
            "line.price_unit": replace(price_basis, text=price_basis.text.rsplit("/", 1)[1].strip()),
            "line.amount": anchor, "line.currency": _printed(money[1]),
        })
    quantities = {key: cell(col, total_label.y) for key, col in (
        ("transport.goods_quantity", 0), ("transport.volume_cbm", 1), ("totals.total_amount", 3),
    )}
    if not detail or not all(quantities.values()):
        return None
    totals = {key: value for key, value in quantities.items() if value is not None}
    totals.update({"transport.goods_unit": _printed(pieces_unit), "transport.volume_unit": _printed(volume_unit),
                   "totals.currency": _printed(money[1])})
    return ContractTable(tuple(detail), totals, locale)
