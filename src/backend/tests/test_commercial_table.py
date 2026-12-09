from app.services.commercial_table import commercial_table_headings, read_contract_table
from app.services.extract import ExtractedRow, apply_contract_table
from app.services.source_layout import Word


def _words(price_basis: str = "/m3") -> tuple[Word, ...]:
    cells = [
        (.04, .30, "1."), (.11, .30, "DESCRIPTION"), (.22, .30, "-"),
        (.29, .30, "QUANTITY"), (.36, .30, "-"), (.40, .30, "PRICE :"),
        (.62, .33, "Quantity"), (.73, .33, "U'Price"), (.78, .33, price_basis), (.87, .33, "Amount"),
        (.56, .36, "(PCS)"), (.65, .36, "(M3)"), (.75, .36, "(USD)"), (.87, .36, "(USD)"),
        (.57, .44, "7,109"), (.66, .447, "86.68"), (.76, .447, "372.88"), (.88, .447, "32,320.64"),
        (.36, .51, "TOTAL"), (.57, .51, "7,109"), (.66, .51, "86.68"), (.88, .51, "32,320.64"),
    ]
    return tuple(Word(text, (x - .01, y - .004, x + .01, y + .004)) for x, y, text in cells)


def test_printed_title_and_contract_columns():
    words = _words()
    assert commercial_table_headings(words)[0][0] == "1. DESCRIPTION - QUANTITY - PRICE :"
    table = read_contract_table(words)
    assert table is not None
    line, = table.lines
    assert line["line.quantity"].text == "7,109"
    assert line["line.volume"].text == "86.68"
    assert line["line.unit_price"].text == "372.88"
    assert line["line.price_unit"].text.casefold() == "m3"
    assert table.totals["totals.total_amount"].text == "32,320.64"
    assert line["line.amount"].box[1] < table.totals["totals.total_amount"].box[1]


def test_corrects_wrong_field_using_proven_columns():
    table = read_contract_table(_words())
    assert table is not None
    wrong = ExtractedRow("line.unit_price", "86.68", "86.68", None, 1, None, None, None,
                        "IMAGE", False, "NEEDS_REVIEW", True, line_index=1)
    corrected = {(r.line_index, r.field_key): r for r in apply_contract_table([wrong], table, 1)}
    assert corrected[(1, "line.unit_price")].normalized_value == "372.88"
    assert corrected[(1, "line.volume")].normalized_value == "86.68"
    assert corrected[(None, "transport.goods_quantity")].normalized_value == "7109"


def test_unidentified_price_basis_does_not_remap_contract_table():
    assert read_contract_table(_words("/PKG")) is None
