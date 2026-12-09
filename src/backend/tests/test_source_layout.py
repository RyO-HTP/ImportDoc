from types import SimpleNamespace

from app.services.party_fields import party_address_evidence, redundant_party_addresses
from app.services.source_layout import Word, party_field_boxes


def test_skewed_commercial_ports_without_colons(monkeypatch, tmp_path):
    from app.services.extract import apply_page_layout

    def row(y, value):
        columns = [(0.05, "PORT"), (0.11, "OF"), (0.15, value[0]), (0.40, value[1]), (0.49, value[2])]
        return [Word(text, (x, y - .023*x, x + width, y - .023*x + .012))
                for (x, text), width in zip(columns, (.05, .03, .1, .08, .08))]

    words = tuple(row(.35, ("LOADING", "SANTOS,", "BRAZIL"))
                  + row(.367, ("DISCHARGE", "KOBE,", "JAPAN")))
    monkeypatch.setattr("app.services.extract.page_words", lambda *_: words)
    for doc_type in ("COMMERCIAL_INVOICE", "PACKING_LIST"):
        rows, _ = apply_page_layout([], tmp_path / "scan.pdf", 1, doc_type)
        assert [(r.field_key, r.raw_value) for r in rows] == [
            ("transport.loading_port", "SANTOS, BRAZIL"), ("transport.discharge_port", "KOBE, JAPAN")]
        assert all(r.page == 2 and r.bbox[0] == .40 for r in rows)


def test_commercial_port_headers_do_not_become_values():
    from app.services.port_labels import read_commercial_ports
    from app.services.source_layout import visual_rows

    words = tuple(Word(text, (x, y, x+.035, y+.01))
                  for y, role in ((.3, "LOADING"), (.32, "DISCHARGE"))
                  for x, text in ((.05, "PORT"), (.095, "OF"), (.14, role), (.40, "VESSEL")))
    assert read_commercial_ports(words, visual_rows(words)) == {}


def test_transport_ports_follow_the_printed_header_columns(monkeypatch, tmp_path):
    from app.services.extract import apply_page_layout
    from app.services.port_labels import read_transport_ports

    def row(x, y, texts):
        return [Word(text, (x + i * .034, y, x + i * .034 + .026, y + .009))
                for i, text in enumerate(texts.split())]

    lines = [
        row(.05, .20, "PLACE OF RECEIPT") + row(.37, .20, "PORT OF LOADING") + row(.70, .20, "DEPARTURE"),
        row(.05, .212, "Some warehouse") + row(.37, .212, "NORFOLK, VA") + row(.70, .212, "Apr 22"),
        row(.05, .225, "PORT OF DISCHARGE") + row(.37, .225, "PLACE OF DELIVERY"),
        row(.82, .232, "VESSEL"),
        row(.05, .238, "CAI MEP,VN") + row(.37, .238, "TERMINAL CAT LAI"),
    ]
    ports = read_transport_ports(lines)
    assert {key: " ".join(word.text for word in value) for key, value in ports.items()} == {
        "transport.loading_port": "NORFOLK, VA", "transport.discharge_port": "CAI MEP,VN",
    }
    assert ports["transport.discharge_port"][0].box[1] == .238
    monkeypatch.setattr("app.services.extract.page_words", lambda *_: tuple(word for line in lines for word in line))
    fields, _ = apply_page_layout([], tmp_path / "bill.pdf", 0, "TRANSPORT_DOCUMENT")
    assert {field.field_key: field.raw_value for field in fields} == {
        "transport.loading_port": "NORFOLK, VA", "transport.discharge_port": "CAI MEP,VN",
    }


def test_eta_and_final_delivery_do_not_fill_an_empty_discharge_cell():
    from app.services.port_labels import read_transport_ports

    def row(x, y, texts):
        return [Word(text, (x + i * .034, y, x + i * .034 + .026, y + .009))
                for i, text in enumerate(texts.split())]

    assert read_transport_ports([
        row(.1, .20, "ETA AT POD: Cai Mep"),
        row(.1, .30, "PORT OF DISCHARGE") + row(.48, .30, "PLACE OF DELIVERY"),
        row(.48, .32, "CAT LAI"),
        row(.1, .325, "CONTAINER"),
    ]) == {}


def test_generic_from_to_is_reclassified_without_creating_a_discharge_port(monkeypatch, tmp_path):
    from app.services.extract import ExtractedRow, apply_page_layout

    words = tuple(Word(token, (i * .09, .24, i * .09 + .075, .25))
                  for i, token in enumerate("From: NORFOLK To: : HOCHIMINH PORT".split()))
    monkeypatch.setattr("app.services.extract.page_words", lambda *_: words)
    old = ExtractedRow("transport.discharge_port", "HOCHIMINH PORT", "HOCHIMINH PORT", None, 1,
                       None, None, .9, "IMAGE", False, "UNREVIEWED", False)
    rows, _ = apply_page_layout([old], tmp_path / "packing.pdf", 0, "PACKING_LIST")
    assert [(row.field_key, row.raw_value) for row in rows] == [("transport.route_to", "HOCHIMINH PORT")]


def test_explicit_hs_code_in_goods_description_recovers_source_without_guessing(tmp_path):
    import pymupdf

    from app.api.review import _printed_hs_codes
    from app.services.extract import apply_page_layout

    path = tmp_path / "delivery-order.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((51, 95), "Delivery order PIN: 35865316")
        page.insert_text((51, 130), "Oak lumber\nHS CODE: 4407.97.0072\nH.S. Code: 4407.97.0072")
        pdf.save(path)

    codes = _printed_hs_codes(str(path), {1}, set())
    assert [code["value"] for code in codes] == ["4407.97.0072", "4407.97.0072"]
    assert all(code["page"] == 1 and code["bbox"][0] > .13 for code in codes)

    rows, _ = apply_page_layout([], path, 0, "DELIVERY_ORDER")
    code, = rows
    assert code.field_key == "transport.reported_hs_code" and code.line_index is None
    assert code.raw_value == "4407.97.0072" and code.normalized_value == "4407970072"
    assert code.bbox == codes[0]["bbox"]


def test_shipping_party_locations_stay_in_their_columns():
    def line(x, y, text):
        return [Word(token, (x + i * .034, y, x + i * .034 + .026, y + .009))
                for i, token in enumerate(text.split())]

    words = tuple(
        line(.05, .10, "SHIPPER") + line(.35, .10, "CONSIGNEE") + line(.65, .10, "NOTIFY PARTY")
        + line(.05, .12, "ALLY GLOBAL LLC") + line(.35, .12, "RETURN GOLD LTD") + line(.65, .12, "RETURN GOLD LTD")
        + line(.05, .14, "317 Libbey Ave.") + line(.05, .16, "Unit B-200")
        + line(.35, .16, "VIET NAM") + line(.65, .16, "VIET NAM")
    )
    shipper_address = SimpleNamespace(field_key="party.shipper.address", raw_value="317 Libbey Ave, Unit B-200")
    consignee = SimpleNamespace(field_key="party.consignee", raw_value="RETURN GOLD LTD")
    notify = SimpleNamespace(field_key="party.notify", raw_value="RETURN GOLD LTD")
    country = SimpleNamespace(field_key="party.consignee.country_code", raw_value="VN")
    boxes = party_field_boxes([shipper_address, consignee, notify, country], words)
    assert boxes[id(shipper_address)][0] == .05 and boxes[id(shipper_address)][1] == .14
    assert boxes[id(consignee)][0] == .35
    assert boxes[id(notify)][0] == .65
    assert boxes[id(country)][0] == .35


def _address(value, *, role="shipper", page=1, box=None, section=7, status="UNREVIEWED"):
    return SimpleNamespace(field_key=f"party.{role}.address", raw_value=value, page=page, bbox=box, cell_ref=None,
                           section_id=section, review_status=status, grounding_verified=bool(box))


def test_repeated_address_read_with_agent_prefix_uses_the_printed_address_box(monkeypatch):
    def line(y, text):
        return [Word(token, (.05 + i * .034, y, .076 + i * .034, y + .009))
                for i, token in enumerate(text.split())]

    words = tuple(line(.10, "SHIPPER") + line(.12, "NVOCC FOR EXAMPLE CO.") + line(.14, "317 Libbey Ave Unit B-200"))
    monkeypatch.setattr("app.services.party_fields.page_words", lambda *_: words)
    address = _address("317 Libbey Ave, Unit B-200")
    duplicate = _address("NVQCC FOR EXAMPLE CO. 317 Libbey Ave, Unit B-200")
    boxes, hidden = party_address_evidence("notice.pdf", [duplicate, address])
    assert hidden == {id(duplicate)}
    assert boxes[id(address)][1] == .14


def test_address_duplicates_preserve_distinct_roles_pages_locations_and_reviewed_values():
    value = "317 Libbey Ave, Unit B-200"
    address = _address(value, box=[.05, .14, .25, .16])
    duplicate = _address("317 Libbey Ave\nUnit B-200")
    rows = [address, duplicate, _address(value, role="notify"), _address(value, page=2), _address(value, section=8),
            _address(value, box=[.05, .30, .25, .32]), _address("371 Libbey Ave, Unit B-200"),
            _address("NVOCC FOR EXAMPLE CO. " + value, status="EDITED")]
    assert redundant_party_addresses(rows) == {id(duplicate)}
