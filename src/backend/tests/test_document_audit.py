from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook

from app.services.consistency_groups import Evidence, Source
from app.services.consistency_matrix import AIR, DELIVERY, IMPORT, INVOICE, PACKING, PAYMENT
from app.services.consistency_rules import MATCH, NOT_APPLICABLE, VERIFY, evaluate
from app.services.excel_reader import unique_cell_ref, workbook_cells
from app.services.export_excel import add_consistency_sheet
from app.services.extract import ExtractionService, _merge_evidence, order_extracted_rows
from app.services.fields import fields_for
from app.services.ingest import normalize_doc_type
from app.services.normalize import infer_trade_locale, normalize_country, number_to_str, parse_trade_decimal
from app.services.page_router import build_page_manifests, group_sections
from app.services.schemas import ExtractionOut


def make_source(index, kind, fields, lines=(), section=None):
    source = Source(index, f"source-{index}.pdf", kind, section_id=section)
    values = [(key, value, None) for key, value in fields.items()]
    values += [(key, value, line) for line, row in enumerate(lines, 1) for key, value in row.items()]
    for offset, (key, value, line) in enumerate(values, 1):
        source.add(Evidence(index * 10000 + (section or 0) * 100 + offset, key, value, value,
                            page=section or 1, grounded=True, line=line))
    return source


def test_iso_codes_and_exact_decimal_locale():
    assert normalize_country("Việt Nam") == "VN"
    assert normalize_country("Hong Kong SAR") == "HK"
    assert normalize_country("BRA") == "BR"
    assert normalize_country("MY") == "MY"
    assert normalize_country("Hoa Ky") == "US"
    assert normalize_country("zz") is None
    assert normalize_country("southern Japan?") is None
    assert parse_trade_decimal("32.320,64") == parse_trade_decimal("32,320.64") == Decimal("32320.64")
    assert parse_trade_decimal("18.690 MBF") is None
    assert parse_trade_decimal("26400.000 KGS", "comma_decimal") == Decimal("26400.000")
    assert parse_trade_decimal("1.2.3") is None
    assert parse_trade_decimal("12 or 34") is None
    assert parse_trade_decimal("32,320.64", "comma_decimal") == Decimal("32320.64")
    assert infer_trade_locale(["18.690", "880.00", "16,447.20"]) == "period_decimal"
    assert infer_trade_locale(["1,200.00", "2.100,25"]) is None
    assert number_to_str(Decimal("123456789012345678901234567890.0123456789")) == "123456789012345678901234567890.0123456789"


def test_two_legacy_declarations_match_localized_amount():
    first = make_source(1, IMPORT, {"declaration.invoice_no": "INV1234", "declaration.invoice_total": "32.320,64"})
    second = make_source(2, IMPORT, {"declaration.invoice_no": "INV1234", "declaration.invoice_total": "32.320,64"})
    checks = evaluate([first, second])[1]
    total, = [check for check in checks if check.rule == "totals.total_amount"]
    assert total.status == MATCH and total.severity == "INFO"
    assert total.comparison_values == {"1:0": "32320.64", "2:0": "32320.64"}


def test_trust_and_source_location_of_legacy_workbook_values(tmp_path):
    path = tmp_path / "declaration.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Tờ khai"
    sheet["G4"] = "10800000000"
    sheet["E10"], sheet["G10"] = "USD", "USD"
    sheet["C45"], sheet["P45"] = "Tổng trị giá hóa đơn", "32.320,64"
    sheet["C47"], sheet["J47"] = "Tổng hệ số phân bổ trị giá", "32.320,64"
    workbook.save(path)
    locations = workbook_cells(str(path))
    assert unique_cell_ref(locations, "10800000000") == "Tờ khai!G4"
    assert unique_cell_ref(locations, "USD") is None
    assert unique_cell_ref(locations, "32.320,64", "Tổng trị giá hóa đơn") == "Tờ khai!P45"
    assert unique_cell_ref(locations, "180") is None


def test_page_boundaries_distinguish_consecutive_documents_of_same_type(tmp_path):
    manifests = build_page_manifests(tmp_path / "none.pdf", ["", "", "", ""])
    sections = group_sections(manifests, [INVOICE, INVOICE, INVOICE, PACKING], [
        {"document_number": "INV1", "title": "Invoice"},
        {},
        {"document_number": "INV2", "title": "Invoice"},
        {"document_number": "PL2", "title": "Packing list"},
    ])
    assert [(s.section_type, s.pages) for s in sections] == [(INVOICE, [0, 1]), (INVOICE, [2]), (PACKING, [3])]
    assert sections[0].page_metadata[0]["title"] == "Invoice"


def test_packing_rows_kept_in_physical_order_and_overlap_only_deduplicated():
    result = ExtractionOut.model_validate({
        "po_no": "PO-001",
        "line_items": [
            {"order_no": "PO-L2", "description": "WOOD PANEL", "quantity": "18.038", "unit": "MBF",
             "gross_weight": "5,622.00", "gross_weight_unit": "KGS", "row_bbox": [.1, .5, .9, .55]},
            {"order_no": "PO-L1", "description": "WOOD PANEL", "quantity": "18.690", "unit": "MBF",
             "gross_weight": "6,000.00", "gross_weight_unit": "KGS", "package_count": "2",
             "package_unit": "bundles", "row_bbox": [.1, .3, .9, .35]},
            {"description": "TOTAL", "quantity": "36.728", "unit": "MBF"},
        ],
    })
    service = ExtractionService(None)
    readings = service._rows_from_result(fields_for(PACKING), result, "TEXT_LAYER", [""], None,
                                         Path("sample.pdf"), PACKING, 0)
    vision = service._rows_from_result(fields_for(PACKING), result, "IMAGE", [], None, Path("sample.pdf"), PACKING, 0)
    later = service._rows_from_result(fields_for(PACKING), result, "IMAGE", [], None, Path("sample.pdf"), PACKING, 1)
    rows = order_extracted_rows(_merge_evidence(_merge_evidence(readings, vision), later))
    by_order = [(r.page, r.line_index, r.raw_value) for r in rows if r.field_key == "line.order_no"]
    assert by_order == [(1, 1, "PO-L1"), (1, 2, "PO-L2"), (2, 3, "PO-L1"), (2, 4, "PO-L2")]
    assert [r.normalized_value for r in rows if r.field_key == "line.quantity"] == ["18.69", "18.038", "18.69", "18.038"]
    assert [r.normalized_value for r in rows if r.field_key == "line.package_count"] == ["2", "2"]
    assert any(r.field_key == "reference.po_no" and r.raw_value == "PO-001" for r in rows)


def test_transport_and_payment_links_and_legitimate_currency_difference():
    assert normalize_doc_type("AWB") == AIR
    assert normalize_doc_type("D/O") == DELIVERY
    assert normalize_doc_type("L/C") == "LETTER_OF_CREDIT"
    airway = make_source(1, AIR, {"transport.air_waybill_no": "123-45678901", "transport.flight_no": "QF100"})
    delivery = make_source(2, DELIVERY, {"transport.air_waybill_no": "12345678901", "transport.flight_no": "QF200"})
    groups, matches = evaluate([airway, delivery])
    assert len(groups) == 1
    assert next(c for c in matches if c.rule == "transport.air_waybill_no").status == MATCH
    assert next(c for c in matches if c.rule == "transport.flight_no").status == VERIFY
    invoice = make_source(3, INVOICE, {"document.doc_number": "INV2026", "totals.currency": "USD", "totals.total_amount": "1000"})
    payment = make_source(4, PAYMENT, {"reference.invoice_no": "INV2026", "payment.currency": "EUR", "payment.amount": "1000"})
    assert next(c for c in evaluate([invoice, payment])[1] if c.rule == "payment.amount").status == NOT_APPLICABLE


def test_same_file_and_export_consistency_snapshot(tmp_path):
    invoice = make_source(1, INVOICE, {"document.doc_number": "INV-77"}, section=1)
    packing = make_source(1, PACKING, {"reference.invoice_no": "INV-77"}, section=2)
    invoice.title, packing.title = "COMMERCIAL INVOICE", "PACKING LIST"
    check = next(check for check in evaluate([invoice, packing])[1] if check.rule == "invoice.identity")
    assert check.metadata()["scope"] == "WITHIN_FILE"
    finding = {**check.metadata(), "title": check.title, "explanation": check.reason, "severity": check.severity,
               "values": [{"source_id": invoice.key, "page": 1, "label": "Số hóa đơn", "raw_value": "INV-77"},
                          {"source_id": packing.key, "page": 2, "label": "Nguồn", "raw_value": "=2+2"}]}
    workbook = Workbook()
    add_consistency_sheet(workbook, {"run": {"id": 10}, "findings": [finding]})
    path = tmp_path / "report.xlsx"
    workbook.save(path)
    reopened = load_workbook(path)
    sheet = reopened["KIEM_TRA_CHEO"]
    assert sheet["A2"].value == 10
    assert sheet["B2"].value == "Trong cùng file"
    assert sheet["E2"].value == "Khớp"
    assert sheet["K2"].value == "Trang 1" and sheet["P2"].value == "Trang 2"
    assert sheet["Q2"].value == "Nguồn: =2+2" and sheet["Q2"].data_type == "s"
    assert sheet["V2"].value == "COMMERCIAL INVOICE" and sheet["W2"].value == "PACKING LIST"
