from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import AuditEvent, ResolvedField
from .consistency_groups import Evidence, Source, group_sources
from .consistency_matrix import BILL, CONTRACT, DELIVERY, INVOICE, LICENSE, NOTICE, ORIGIN, PACKING, PHYTO
from .consistency_rules import fact, gross_total, header, package_total
from .normalize import normalize_country, normalize_currency, normalize_date, parse_trade_decimal

COMPLETE, VERIFY, MISSING, NA, AUTO = "COMPLETE", "VERIFY", "MISSING", "NOT_APPLICABLE", "CUSTOMS_AUTO"
READINESS_LABELS = {
    COMPLETE: "Đầy đủ và đã xác minh",
    VERIFY: "Có dữ liệu nhưng cần xác minh",
    MISSING: "Thiếu thông tin cần bổ sung",
    NA: "Không áp dụng",
    AUTO: "Hệ thống hải quan tự động xác định",
}
READINESS_ACTION = "CUSTOMS_READINESS_REVIEWED"
LEGAL_URL = "https://files.customs.gov.vn/CustomsCMS/DONG_NAI/2025/12/26/121_2025_TT_BTC_18_12_2025.pdf"
DECLARATION_BASIS = "Mẫu số 01 Phụ lục II Thông tư 38/2015/TT-BTC, được sửa đổi tại Phụ lục I Thông tư 121/2025/TT-BTC."

TRADE = frozenset({INVOICE, CONTRACT})
SHIPPING = frozenset({BILL, NOTICE, DELIVERY})
PACKING_BILL = frozenset({PACKING, BILL})
ORIGIN_DOCS = frozenset({INVOICE, PACKING, ORIGIN, CONTRACT})


@dataclass(frozen=True)
class Criterion:
    key: str
    group: str
    label: str
    sources: tuple[str, ...] = ()
    types: frozenset[str] = frozenset()
    method: str = "Chứng từ"
    shape: str = "text"
    checks: tuple[str, ...] = ()
    required: bool = True


HEADER = (
    Criterion("declaration.importer_tax_code", "Doanh nghiệp", "Mã số thuế người nhập khẩu",
              ("party.importer.tax_code", "party.buyer.tax_code", "party.consignee.tax_code"),
              TRADE | SHIPPING, "Xác nhận doanh nghiệp", "tax"),
    Criterion("declaration.importer_name", "Doanh nghiệp", "Tên người nhập khẩu",
              ("party.importer", "party.buyer", "party.consignee"), TRADE | SHIPPING,
              "Xác nhận doanh nghiệp", checks=("party.buyer",)),
    Criterion("declaration.importer_address", "Doanh nghiệp", "Địa chỉ người nhập khẩu",
              ("party.importer.address", "party.buyer.address", "party.consignee.address"), TRADE | SHIPPING,
              "Xác nhận doanh nghiệp"),
    Criterion("declaration.exporter_name", "Doanh nghiệp", "Tên người xuất khẩu theo giao dịch",
              ("party.exporter", "party.seller"), TRADE, "Xác nhận nghiệp vụ", checks=("party.seller",)),
    Criterion("declaration.exporter_address", "Doanh nghiệp", "Địa chỉ người xuất khẩu",
              ("party.exporter.address", "party.seller.address"), TRADE, "Xác nhận nghiệp vụ"),
    Criterion("declaration.invoice_no", "Hóa đơn và trị giá", "Số hóa đơn", ("invoice.identity",),
              frozenset({INVOICE}), checks=("invoice.identity",)),
    Criterion("declaration.invoice_date", "Hóa đơn và trị giá", "Ngày hóa đơn", ("invoice.date",),
              frozenset({INVOICE}), shape="date"),
    Criterion("declaration.invoice_total", "Hóa đơn và trị giá", "Tổng trị giá hóa đơn", ("totals.total_amount",),
              frozenset({INVOICE}), shape="nonnegative", checks=("totals.total_amount", "invoice_subtotal")),
    Criterion("declaration.invoice_currency", "Hóa đơn và trị giá", "Đồng tiền hóa đơn", ("totals.currency",),
              frozenset({INVOICE}), shape="currency", checks=("totals.currency", "payment.currency")),
    Criterion("declaration.invoice_terms", "Hóa đơn và trị giá", "Điều kiện Incoterms", ("transport.invoice_terms",),
              TRADE, shape="incoterm", checks=("transport.invoice_terms",)),
    Criterion("declaration.valuation_basis", "Hóa đơn và trị giá", "Cơ sở trị giá và các khoản điều chỉnh",
              method="Xác nhận nghiệp vụ"),
    Criterion("declaration.bill_of_lading_no", "Vận tải FCL", "Số vận đơn khai báo",
              ("transport.house_waybill_no", "transport.waybill_no", "transport.master_waybill_no"),
              frozenset({BILL}), checks=("transport.waybill_no",)),
    Criterion("declaration.transport_vessel", "Vận tải FCL", "Tên tàu khai báo",
              ("transport.vessel",), SHIPPING, "Xác nhận chặng vận tải", checks=("transport.vessel", "transport.voyage")),
    Criterion("declaration.cargo_arrival_date", "Vận tải FCL", "Ngày hàng đến dùng để khai",
              ("transport.actual_arrival_date", "transport.arrival_date"), SHIPPING, "Xác nhận chặng vận tải", "date"),
    Criterion("declaration.package_count", "Vận tải FCL", "Tổng số kiện và đơn vị đóng gói",
              types=PACKING_BILL, shape="packages", checks=("transport.packages", "line.package_count")),
    Criterion("declaration.gross_weight", "Vận tải FCL", "Tổng khối lượng cả bì (kg)",
              types=PACKING_BILL | SHIPPING, shape="gross", checks=("transport.gross_weight_kg", "line.gross_weight")),
    Criterion("transport.volume_cbm", "Vận tải FCL", "Tổng thể tích (m³)",
              ("transport.volume_cbm",), PACKING_BILL, required=False, checks=("transport.volume_cbm",)),
    Criterion("transport.containers", "Vận tải FCL", "Danh sách số container", ("transport.containers",),
              PACKING_BILL, shape="containers", checks=("transport.containers", "container_count")),
    Criterion("transport.seal_no", "Vận tải FCL", "Số seal theo container", ("transport.seal_no",), PACKING_BILL,
              required=False, checks=("line.seal_no",)),
    Criterion("declaration.declaration_kind", "Loại hình và địa điểm", "Mã loại hình", method="Tra cứu và xác nhận", shape="kind"),
    Criterion("declaration.customs_office", "Loại hình và địa điểm", "Mã cơ quan hải quan đăng ký", method="Tra cứu và xác nhận", shape="code"),
    Criterion("declaration.warehouse_code", "Loại hình và địa điểm", "Mã địa điểm lưu giữ hàng chờ thông quan",
              method="Tra cứu và xác nhận", shape="code"),
    Criterion("declaration.loading_port_code", "Loại hình và địa điểm", "Mã cảng xếp hàng (POL)",
              ("transport.loading_port",), SHIPPING | TRADE | {PACKING}, "Tra cứu bảng mã", "code", checks=("transport.loading_port",)),
    Criterion("declaration.discharge_port_code", "Loại hình và địa điểm", "Mã cảng dỡ hàng (POD)",
              ("transport.discharge_port",), SHIPPING, "Tra cứu bảng mã", "code", checks=("transport.discharge_port",)),
    Criterion("policy.item", "Chính sách mặt hàng", "Rà soát chính sách mặt hàng và điều kiện nhập khẩu",
              method="Tra cứu theo mã HS, hàng hóa và loại hình"),
)

GOODS = (
    ("description", "Tên và mô tả hàng hóa", ("line.description",), "text", "Chứng từ", ("line.description",)),
    ("quantity_1", "Số lượng khai báo", ("line.quantity",), "positive", "Xác nhận nghiệp vụ", ("line.quantity", "packing.order_mbf")),
    ("quantity_1_unit", "Đơn vị tính khai báo", ("line.unit",), "code", "Tra cứu bảng mã", ("line.unit",)),
    ("unit_price", "Đơn giá hóa đơn", ("line.unit_price",), "nonnegative", "Chứng từ", ("line.unit_price", "invoice_line")),
    ("invoice_amount", "Trị giá dòng hàng", ("line.amount",), "nonnegative", "Chứng từ", ("invoice_line", "invoice_subtotal")),
    ("hs_code", "Mã HS Việt Nam (8 số)", ("line.hs_code",), "hs", "Tra cứu và xác nhận", ("line.hs_code",)),
    ("origin_country_code", "Xuất xứ", ("line.origin_country_code",), "country", "Xác nhận xuất xứ", ("line.origin_country_code", "transport.origin_country_code")),
    ("import_duty_rate_code", "Mã biểu thuế nhập khẩu", (), "code", "Tra cứu biểu thuế và xác nhận", ()),
    ("import_duty_rate", "Thuế suất nhập khẩu áp dụng", (), "rate", "Tra cứu biểu thuế và xác nhận", ()),
    ("vat_rate", "Thuế suất GTGT áp dụng", (), "rate", "Tra cứu biểu thuế và xác nhận", ()),
)

DOC_REQUIREMENTS = (
    ("invoice", "Hóa đơn thương mại hoặc chứng từ tương đương", frozenset({INVOICE}), "b", True),
    ("bill", "Vận đơn hoặc chứng từ vận tải tương đương", frozenset({BILL}), "c", True),
    ("origin", "Chứng từ chứng nhận xuất xứ", frozenset({ORIGIN}), "h", False),
    ("license", "Giấy phép / văn bản cho phép nhập khẩu", frozenset({LICENSE}), "d", False),
    ("inspection", "Chứng nhận kiểm tra chuyên ngành", frozenset({PHYTO, "SPECIALIZED_CERTIFICATE"}), "đ", False),
)

def valid_value(value: str, shape: str) -> bool:
    if shape in {"positive", "nonnegative", "rate", "packages", "gross"}:
        if shape == "packages":
            number, _, unit = value.strip().partition(" ")
            quantity = parse_trade_decimal(number, "period_decimal")
            return bool(unit and quantity is not None and quantity > 0 and quantity == quantity.to_integral_value())
        number = parse_trade_decimal(value.strip().removesuffix("%").strip() if shape == "rate" else value, "period_decimal")
        return number is not None and (number > 0 if shape in {"positive", "gross"} else number >= 0)
    if shape == "country":
        return bool(normalize_country(value))
    if shape == "currency":
        return bool(normalize_currency(value))
    if shape == "date":
        return bool(normalize_date(value))
    if shape == "incoterm":
        return bool(re.match(r"^(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP|DAT)(?:\b|$)", value.upper()))
    if shape == "containers":
        return all(re.fullmatch(r"[A-Z]{4}[0-9]{7}", part.strip().upper()) for part in re.split("[,;\n]", value))
    patterns = {"tax": r"\d{10}(?:-?\d{3})?", "hs": r"\d{8}", "kind": r"[A-Z]\d{2}", "code": r"[A-Z0-9]{2,12}"}
    return bool(re.fullmatch(patterns[shape], value.strip().upper())) if shape in patterns else bool(value.strip())


async def _decisions(session: AsyncSession, shipment_id: int, snapshot: str) -> dict:
    events = (await session.scalars(select(AuditEvent).where(
        AuditEvent.entity == "shipment", AuditEvent.entity_id == str(shipment_id),
        AuditEvent.action == READINESS_ACTION,
    ).order_by(AuditEvent.id.desc()))).all()
    result = {}
    for event in events:
        if event.payload:
            result.setdefault(event.payload["key"], event.payload)
    return {key: data for key, data in result.items() if data.get("snapshot") == snapshot}


def _sources_for(groups: list[list[Source]]) -> tuple[list[Source], str | None, bool]:
    main = [group for group in groups if any(s.doc_type in {INVOICE, BILL} for s in group)]
    if len(main) > 1:
        return [], "Có nhiều nhóm hóa đơn hoặc vận đơn. Cần xác nhận phạm vi của từng tờ khai.", True
    if main:
        return main[0], None, False
    return [], "Cần có nguồn hóa đơn hoặc vận đơn để xác định phạm vi khai báo.", False


def _from_headers(criterion: Criterion, sources: list[Source]) -> list[tuple[Source, Evidence]]:
    allowed = [s for s in sources if s.status == "EXTRACTED" and s.doc_type in criterion.types]
    if criterion.shape == "gross":
        return [(s, e) for s in allowed for e in gross_total(s).evidence if e.key.endswith(("gross_weight", "gross_weight_kg"))]
    if criterion.shape == "packages":
        return [(s, e) for s in allowed for e in package_total(s)[0].evidence
                if e.key in {"transport.packages", "packing.total_bundles"}]
    for key in criterion.sources:
        result = [(s, e) for s in allowed for e in s.evidence(key) if e.value]
        if result:
            return result
    return []


def _suggestion(criterion: Criterion, sources: list[Source], evidence: list[tuple[Source, Evidence]]) -> str | None:
    if criterion.shape in {"gross", "packages", "containers"}:
        for source in sources:
            if source.doc_type not in criterion.types or source.status != "EXTRACTED":
                continue
            if criterion.shape == "gross":
                weight = gross_total(source)
                if weight.value is not None:
                    return format(weight.value, "f")
            elif criterion.shape == "packages":
                count, unit = package_total(source)
                if count.value is not None and unit.value:
                    return f"{count.value} {unit.value}"
            else:
                boxes = header(source, "transport.containers", "containers")
                if boxes.value:
                    return ", ".join(sorted(boxes.value))
        return None
    return evidence[0][1].value if evidence else None


async def build_readiness(session: AsyncSession, shipment_id: int, sources: list[Source], findings: list[dict],
                          snapshot: str, check_current: bool, value_payload) -> dict:
    groups, _ = group_sources(sources)
    selected, scope_issue, scope_ambiguous = _sources_for(groups)
    selected = sorted(selected, key=lambda s: (s.doc_type != BILL, s.doc_type != INVOICE, s.document_id, s.section_id or 0))
    selected_ids = {s.key for s in selected}
    decisions = await _decisions(session, shipment_id, snapshot)
    resolved = {}
    if selected:
        rows = (await session.scalars(select(ResolvedField).where(
            ResolvedField.shipment_id == shipment_id, ResolvedField.template_version == "tokhai_import_v1",
            ResolvedField.document_role == "BUSINESS_INPUT", ResolvedField.origin != "CUSTOMS_GENERATED",
        ))).all()
        resolved = {r.target_key: r for r in rows if r.value and r.state in {"RESOLVED", "NEEDS_REVIEW", "STALE_REVIEW"}}
    relevant = [finding for finding in findings
                if not finding.get("sources") or all(s["id"] in selected_ids for s in finding["sources"])]
    output = []

    def add(criterion, evidence, suggested, *, required=None, status=None, basis=DECLARATION_BASIS,
            document=None, document_sources=(), from_resolved=True):
        key = criterion.key
        needed = criterion.required if required is None else required
        decision = decisions.get(key, {})
        previous = resolved.get(key) if from_resolved else None
        value = decision.get("value") or (previous.value if previous else suggested)
        evidence_ids = {e.id for _, e in evidence}
        document_ids = {source["id"] for source in document_sources}
        comparisons = [item for item in relevant if item["field_key"] in criterion.checks and (
            not key.startswith("goods.") or any(v["field_id"] in evidence_ids for v in item.get("values", []))
        ) and (not document or any(source["id"] in document_ids for source in item.get("sources", [])))
            and (key != "declaration.discharge_port_code" or any(source["doc_type"] in SHIPPING for source in item.get("sources", [])))]
        linked = [item for item in comparisons if item["status"] in {"MISMATCH", "VERIFY"}]
        missing_checks = [item for item in comparisons if item["status"] == "MISSING"]
        matched = [item for item in comparisons if item["status"] == "MATCH"]
        rejected = any(item["status"] == "MISMATCH" for item in linked)
        if status is None:
            if decision.get("decision") == "CONFIRM" and value and valid_value(value, criterion.shape) and not rejected:
                status = COMPLETE
            elif not value and not evidence:
                status = MISSING if needed else NA
            else:
                status = VERIFY
        if status == COMPLETE and rejected:
            status = VERIFY
        if linked:
            comparison = "Có kết quả đối chiếu cần xác minh"
        elif missing_checks:
            comparison = "Thiếu giá trị để đối chiếu"
        elif matched:
            comparison = "Đã đối chiếu · Khớp"
        elif document_sources:
            comparison = "Đã tìm thấy chứng từ trong hồ sơ"
        elif document:
            comparison = "Đã xác nhận từ nguồn tra cứu" if status == COMPLETE else "Chưa tìm thấy chứng từ trong hồ sơ"
        elif evidence:
            comparison = "Đã có dữ liệu từ chứng từ nguồn"
        elif value:
            comparison = "Đã có giá trị dùng để rà soát"
        else:
            comparison = "Cần bổ sung từ chứng từ hoặc tra cứu"
        output.append({
            "key": key, "group": criterion.group, "label": criterion.label, "method": criterion.method, "required": needed,
            "shape": criterion.shape, "editable": status != AUTO and key != "goods.lines",
            "status": status, "status_label": READINESS_LABELS[status], "value": value,
            "sources": [value_payload(s, e) for s, e in evidence], "basis": basis, "basis_url": LEGAL_URL,
            "finding_ids": [entry["id"] for entry in (*linked, *missing_checks, *matched)], "document_sources": list(document_sources),
            "comparison": comparison,
            "document": document, "decision": decision.get("decision"), "reason": decision.get("reason"),
        })

    for name, label, types, point, standard in DOC_REQUIREMENTS:
        key = f"document.{name}"
        checks = {"invoice": ("invoice.identity",), "bill": ("transport.waybill_no",)}
        entry = Criterion(key, "Chứng từ", label, method="Hồ sơ / chứng từ điện tử", checks=checks.get(name, ()))
        files = [s for s in selected if s.doc_type in types and s.status == "EXTRACTED"]
        is_required = decisions.get(key, {}).get("decision") in {"REQUIRE", "CONFIRM"} or standard
        decision = decisions.get(key, {}).get("decision")
        evidence = [(s, e) for s in files for e in (s.evidence("invoice.identity") or s.evidence("transport.waybill_no")
                                                     or s.evidence("document.doc_number")) if e.value][:4]
        if decision == "NOT_APPLICABLE":
            status, is_required = NA, False
        elif decision == "CONFIRM":
            status = COMPLETE
        elif files:
            status = VERIFY
        else:
            status = MISSING if is_required else NA
        add(entry, evidence, evidence[0][1].value if evidence else None, required=is_required or bool(files and status == VERIFY), status=status,
            basis=f"Điểm {point} khoản 2 Điều 16 Thông tư 38/2015/TT-BTC, sửa đổi bởi khoản 4 Điều 1 Thông tư 121/2025/TT-BTC.",
            document="STANDARD" if standard else "CONDITIONAL", document_sources=[s.as_dict() for s in files])

    for entry in HEADER:
        evidence = _from_headers(entry, selected)
        if entry.key in {"declaration.invoice_no", "declaration.invoice_date", "declaration.invoice_total",
                         "declaration.invoice_currency", "declaration.invoice_terms"} and decisions.get("document.invoice", {}).get("decision") == "NOT_APPLICABLE":
            add(entry, evidence, _suggestion(entry, selected, evidence), required=False, status=NA)
        else:
            add(entry, evidence, _suggestion(entry, selected, evidence))
    policy_row = next(row for row in output if row["key"] == "policy.item")
    open_requirements = [row["label"] for row in output if row["document"] == "CONDITIONAL" and
                         row["decision"] not in {"REQUIRE", "CONFIRM", "NOT_APPLICABLE"}]
    if policy_row["status"] == COMPLETE and open_requirements:
        policy_row.update(status=VERIFY, status_label=READINESS_LABELS[VERIFY],
                          comparison="Còn yêu cầu chứng từ cần xác nhận: " + ", ".join(open_requirements))
    if any(len({s.key for s in selected if s.doc_type == kind}) > 1 for kind in (INVOICE, BILL)):
        add(Criterion("declaration.multiple_references", "Phạm vi khai báo", "Phân bổ nhiều hóa đơn hoặc vận đơn",
                      method="Xác nhận phạm vi từng chứng từ và phần hàng tương ứng"), [], None,
            basis="Điểm i khoản 1 Điều 18 và Mẫu số 01 Phụ lục II. " + DECLARATION_BASIS)

    lines = [(source, row) for source in selected if source.doc_type == INVOICE and source.status == "EXTRACTED"
             for row in source.lines.values() if any(e.value for e in row.get("line.description", [])
                                                   + row.get("line.sku", []) + row.get("line.quantity", []))]
    if not lines:
        add(Criterion("goods.lines", "Hàng hóa", "Danh sách dòng hàng dùng để khai", method="Hóa đơn / xác nhận nghiệp vụ"),
            [], None, status=MISSING)
    for seq, (source, row) in enumerate(lines, 1):
        for attr, label, keys, shape, method, checks in GOODS:
            evidence = [(source, e) for key in keys for e in row.get(key, []) if e.value]
            if attr == "origin_country_code" and not evidence:
                evidence = [(source, e) for e in source.evidence("transport.origin_country_code") if e.value]
            entry = Criterion(f"goods.{seq}.{attr}", f"Dòng hàng {seq}", label, keys, method=method, shape=shape, checks=checks)
            add(entry, evidence, evidence[0][1].value if evidence else None,
                from_resolved=len({s.key for s, _ in lines}) == 1)
    for key, label in (("declaration.declaration_no", "Số tờ khai"), ("declaration.registered_at", "Thời điểm đăng ký"),
                       ("declaration.check_code", "Kết quả phân luồng")):
        add(Criterion(key, "Hệ thống hải quan", label, method="Phản hồi của hệ thống", required=False), [], None,
            status=AUTO, from_resolved=False)

    unresolved = [row for row in output if row["required"] and row["status"] not in {COMPLETE, NA}]
    blocking_findings = [finding["id"] for finding in relevant if finding["status"] == "MISMATCH"
                         and finding["severity"] == "ERROR" and not finding.get("dismissed")]
    return {
        "ready": bool(check_current and not scope_issue and not unresolved and not blocking_findings),
        "snapshot": snapshot, "check_current": check_current, "scope_issue": scope_issue,
        "scope_ambiguous": scope_ambiguous,
        "criteria": output, "missing": sum(row["status"] == MISSING for row in unresolved),
        "verify": sum(row["status"] == VERIFY for row in unresolved), "blocking_findings": blocking_findings,
    }
