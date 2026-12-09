from types import SimpleNamespace

from app.services.declaration_compare import Value, _duplicate_goods_sources, compare
from app.services.declaration_compare_reader import read_declaration_comparison


def test_reorders_goods_preserves_identifiers_and_uses_only_equivalent_fields():
    first = {
        "description": Value("Item A"), "hs_code": Value("01010101", reviewed=True),
        "quantity_1": Value("5"), "quantity_1_unit": Value("PCS"),
    }
    second = {
        "description": Value("Item B"), "hs_code": Value("01010102", reviewed=True),
        "quantity_1": Value("9"), "quantity_1_unit": Value("pieces"),
    }
    shipment = ({
        "invoice_no": Value("001A-3"), "invoice_total": Value("32,320.64"),
        "net_weight": Value("3", unit="KGM"),
    }, [first, second])
    declaration = ({
        "invoice_no": Value("01A-3", page=1), "invoice_total": Value("32.320,64"),
        "gross_weight": Value("5", unit="KGM"), "total_customs_value": Value("900000"),
    }, [second, {**first, "quantity_1": Value("6", cell="TKN!V153")}])

    result = compare(shipment, declaration)

    assert (result["compared"], result["matched"], result["mismatched"], result["skipped"]) == (10, 8, 2, 2)
    assert result["differences"][0]["page"] == 1
    assert result["differences"][1]["cell_ref"] == "TKN!V153"
    assert any(row["shipment_value"] == "32,320.64" and row["declaration_value"] == "32.320,64"
               for row in result["matches"])


def test_ambiguous_goods_are_not_matched_by_row_number():
    first = {"description": Value("Item"), "quantity_1": Value("1"), "quantity_1_unit": Value("PCS")}
    second = {**first, "quantity_1": Value("2")}

    result = compare(({}, [first, second]), ({}, [second, first]))

    assert result["skipped"] == 12
    assert result["compared"] == 0 and not result["matches"] and not result["differences"]
    assert len(result["skip_details"]) == 1


def test_transport_and_invoice_details_compare_only_with_correct_scope():
    left = {
        "transport_vessel": Value("M/V DONGJIN VOYAGER"),
        "transport_voyage": Value("0634S"),
        "payment_method": Value("Wire transfer after delivery"),
        "package_count": Value("3"),
        "package_unit": Value("pieces"),
        "loading_port_code": Value("SHEN ZHEN, CHINA"),
    }
    right = {
        "transport_vessel": Value("DONGJIN VOYAGER"),
        "transport_voyage": Value("634S", cell="TKN!Z34"),
        "payment_method": Value("T/T"),
        "package_count": Value("3"),
        "package_unit": Value("PP"),
        "loading_port_code": Value("CNSZX"),
        "loading_port_name": Value("SHENZHEN", cell="TKN!Z32"),
    }
    a = {"description": Value("Paper"), "hs_code": Value("48119099"),
         "invoice_amount": Value("100.00"), "unit_price_currency": Value("USD")}
    b = {"description": Value("Paper"), "hs_code": Value("48119000"),
         "invoice_amount": Value("110,00", cell="TKN!I155"), "unit_price_currency": Value("USD")}

    report = compare((left, [a]), (right, [b]))

    assert {row["label"] for row in report["differences"]} == {"Số chuyến", "Trị giá hóa đơn từng dòng · Paper"}
    assert {row["label"] for row in report["matches"]} >= {
        "Tên tàu", "Phương thức thanh toán", "Tổng số kiện", "Đơn vị đóng gói", "Cảng xếp hàng",
    }
    assert report["skipped"] == 1


def test_same_invoice_bridges_different_languages_only_for_unique_quantity_and_amount():
    header = {"invoice_no": Value("0007")}
    line = {"description": Value("Decorative paper"), "quantity_1": Value("100"),
            "quantity_1_unit": Value("MTK"), "invoice_amount": Value("150.00"), "unit_price_currency": Value("USD")}
    declared = {**line, "description": Value("Giấy trang trí", page=2)}
    report = compare((header, [line]), (header, [declared]))
    assert report["matched"] == 5
    assert report["needs_review"][0]["page"] == 2
    assert compare((header, [line, line]), (header, [declared]))["compared"] == 1
    assert compare((header, [line]), ({"invoice_no": Value("0008")}, [declared]))["compared"] == 1


def test_same_amounts_on_distinct_printed_rows_remain_separate():
    fields = []
    for line, y in ((10, 0.4), (11, 0.4), (12, 0.5)):
        for key in ("line.quantity", "line.amount"):
            fields.append(SimpleNamespace(
                line_item_id=line, field_key=key, bbox=[0.5, y, 0.6, y + 0.01], cell_ref=None,
                normalized_value="150", document_id=1, section_id=2, page=1,
            ))
    assert _duplicate_goods_sources(fields) == {11: 10}


def test_bilingual_importer_address_keeps_plot_and_map_numbers():
    english = Value("Land plot No. 370, map sheet No. 18, quarter 1, Binh Co ward, Ho Chi Minh City, Viet Nam")
    vietnamese = "Thửa đất số 370, tờ bản đồ số 18, Khu phố 1, P. Bình Cơ, TP. Hồ Chí Minh, Việt Nam"
    shipment = ({"importer_address": english}, [])
    assert compare(shipment, ({"importer_address": Value(vietnamese)}, []))["matched"] == 1
    assert compare(shipment, ({"importer_address": Value(vietnamese.replace("370", "371"))}, []))["mismatched"] == 1


def test_bilingual_importer_address_matches_named_quarter():
    english = Value("Sample Quarter, Example Ward, Ho Chi Minh City, 75412 Viet Nam")
    vietnamese = "Khu phố Sample, Phường Example, Thành phố Hồ Chí Minh, Việt Nam"
    shipment = ({"importer_address": english}, [])
    assert compare(shipment, ({"importer_address": Value(vietnamese)}, []))["matched"] == 1
    assert compare(shipment, ({"importer_address": Value(vietnamese.replace("Sample", "Other"))}, []))["mismatched"] == 1


def test_bill_date_prefix_needs_same_source_and_exact_identifier():
    shipment = ({
        "bill_of_lading_no": Value("001A-02", source="bill.pdf"),
        "bill_issue_date": Value("25/08/2026", source="bill.pdf"),
    }, [])
    assert compare(shipment, ({"bill_of_lading_no": Value("250826001A-02")}, []))["matched"] == 1
    for number in ("240826001A-02", "25082601A-02", "250826001A02"):
        assert compare(shipment, ({"bill_of_lading_no": Value(number)}, []))["mismatched"] == 1


def test_payment_other_requires_evidence_and_decimals_keep_visible_precision():
    header = {"payment_method": Value("T/T")}
    assert compare((header, []), ({"payment_method": Value("KC")}, []))["skipped"] == 1
    details = {"payment_method": Value("KC"), "payment_detail": Value("T/T", cell="TKN!D64")}
    assert compare((header, []), (details, []))["matches"][0]["cell_ref"] == "TKN!D64"
    details["payment_detail"] = Value("LC", cell="TKN!D64")
    assert compare((header, []), (details, []))["mismatched"] == 1

    invoice = {"description": Value("Decorative paper"), "quantity_1": Value("48768"),
               "quantity_1_unit": Value("MTK"), "invoice_amount": Value("15603.50"),
               "unit_price_currency": Value("USD"), "unit_price": Value("0.320", locale="period_decimal")}
    declared = {**invoice, "unit_price": Value("0,319954"), "unit_price_unit": Value("MTK")}
    report = compare(({}, [invoice]), ({}, [declared]))
    assert any("thập phân" in row.get("reason", "") for row in report["matches"])
    declared["invoice_amount"] = Value("15601.50")
    assert report["mismatched"] == 0 and compare(({}, [invoice]), ({}, [declared]))["mismatched"] == 2


def test_ambiguous_lines_do_not_block_another_independent_pair():
    repeat = {"description": Value("Wood"), "private_management_code": Value("A01")}
    separate = {"description": Value("Paper"), "quantity_1_unit": Value("MTK")}
    report = compare(({}, [repeat, repeat, separate]), ({}, [repeat, repeat, separate]))
    assert report["matched"] == 2
    assert report["skipped"] == 4


async def test_pdf_amended_declaration_reads_labelled_values_without_ai():
    pages = [
        """<IMP>                          1/2
Tờ khai bổ sung hàng hóa nhập khẩu (người khai Hải quan thực hiện)
Người nhập khẩu
Mã    0123456789
Tên    BÊN MUA
Địa chỉ    Quận 1, TP. Hồ Chí Minh
Người ủy thác nhập khẩu
Mã    9999999999
Người xuất khẩu
Tên    BÊN BÁN
Mã bưu chính
45 MARINE STREET    FLOOR 2
Địa chỉ    SYDNEY    AUSTRALIA
Mã nước    AU
Người ủy thác xuất khẩu
Số vận đơn                    Địa điểm lưu kho    02CIS01    KHO A
1   001BL-99                  Địa điểm dỡ hàng    VNCLI    CANG CAT LAI (HCM)
2                             Địa điểm xếp hàng    AUSYD    SYDNEY
3                             Phương tiện vận chuyển
4                             9999   EXAMPLE VESSEL 397N
5                             Ngày hàng đến    18/06/2026
Số lượng    29   BE           Ký hiệu và số hiệu
Tổng trọng lượng hàng (Gross)    45.911 KGM    23/06/2026
Số lượng container    2
Số hóa đơn    A - 00111
Ngày phát hành    16/04/2026
Phương thức thanh toán    KC
Tổng trị giá hóa đơn    A - CIF - USD -    32.320,64
Tổng trị giá tính thuế    844.538.323,2
Chi tiết khai trị giá
Thời gian giao hàng, Phuong thuc
thanh toan :T/T

Tổng số dòng hàng của tờ khai    1""",
        """<IMP>                          2/2
<01>
Mã sốhàng hóa    44079790    Mã quản lý riêng    143PB
Mô tả hàng hóa    Gỗ xẻ, dày
26 mm

Số lượng (1)    86,68 MTQ
Trị giá hóa đơn    32.320,64    Đơn giá hóa đơn    372,87309 USD    MTQ
Số tiền thuế    VND    Nước xuất xứ    US    - U.S.A.
""",
    ]
    header, goods = await read_declaration_comparison(None, "tkn.pdf", None, {"pages": pages, "grid": None})
    assert header["importer_tax_code"].text == "0123456789"
    assert header["importer_address"].text == "Quận 1, TP. Hồ Chí Minh"
    assert header["exporter_address"].text == "45 MARINE STREET FLOOR 2 SYDNEY AUSTRALIA"
    assert header["exporter_country_code"].text == "AU"
    assert header["export_country_code"] is None
    assert header["bill_of_lading_no"].text == "001BL-99"
    assert header["transport_vessel"].text == "EXAMPLE VESSEL"
    assert header["transport_voyage"].text == "397N"
    assert header["cargo_arrival_date"].text == "18/06/2026"
    assert header["invoice_no"].text == "00111"
    assert header["invoice_date"].text == "16/04/2026"
    assert header["invoice_total"].text == "32.320,64"
    assert header["payment_detail"].text == "T/T"
    assert header["container_count"].text == "2"
    assert goods[0]["hs_code"].text == "44079790"
    assert goods[0]["hs_code"].page == 2
    assert goods[0]["description"].text == "Gỗ xẻ, dày 26 mm"
    assert goods[0]["origin_country_code"].text == "US"
    assert goods[0]["unit_price_currency"].text == "USD"
    assert goods[0]["quantity_1_unit"].text == "MTQ"

    shipment = {
        "invoice_no": Value("00111"),
        "package_count": Value("29"),
        "package_unit": Value("Bundles"),
        "gross_weight": Value("45911", unit="KGS"),
        "export_country_code": Value("US"),
        "cargo_arrival_date": Value("09 Jun 2026"),
    }
    report = compare((shipment, []), (header, []))
    assert {row["label"] for row in report["matches"]} == {
        "Số hóa đơn", "Tổng số kiện", "Đơn vị đóng gói", "Tổng trọng lượng cả bì",
    }
    assert report["differences"][0]["label"] == "Ngày hàng đến (ETA)"
    assert next(row for row in report["skip_details"] if row["label"] == "Nước xuất khẩu")["declaration_value"] is None
