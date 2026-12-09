"""Read-only comparison of an uploaded declaration with one shipment."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext

from sqlalchemy import func, select

from ..models import DeclarationFieldSource, Document, ExtractedField, FieldValueHistory, ResolvedField
from .consistency_groups import PLACEHOLDERS, container_numbers, folded, port_code, words
from .consistency_rules import INCOTERMS, MASS_FACTORS, _description, _normalized_port, _unit
from .consistency_text import declaration_address_key, declaration_company_key, payment_method_and_terms
from .normalize import infer_trade_locale, normalize_country, normalize_currency, normalize_date, parse_trade_decimal
from .resolution import REFERENCE_DOC_TYPES, effective_type, load_consistent_snapshot
from .target_catalog import HEADER_SOURCES, unit_code


INVOICE = "COMMERCIAL_INVOICE"
BILL = "TRANSPORT_DOCUMENT"
PACKING = "PACKING_LIST"
TRANSPORT = (BILL, "ARRIVAL_NOTICE", "DELIVERY_ORDER", PACKING)
ARRIVAL = ("ARRIVAL_NOTICE", "DELIVERY_ORDER", BILL)
COMMERCIAL = (INVOICE, "SALES_CONTRACT_PO")
PARTY_SOURCES = COMMERCIAL + (BILL, PACKING, "ARRIVAL_NOTICE", "DELIVERY_ORDER")

# Reference key, label, normalization, equivalent source keys, preferred document types.
HEADER = (
    ("importer_name", "Tên người nhập khẩu", "company", ("party.importer",), ()),
    ("importer_tax_code", "Mã số thuế người nhập khẩu", "id", ("party.importer.tax_code",), ()),
    ("importer_address", "Địa chỉ người nhập khẩu", "address", ("party.importer.address",), ()),
    ("exporter_name", "Tên người xuất khẩu", "company", ("party.exporter",), ()),
    ("exporter_tax_code", "Mã số thuế người xuất khẩu", "id", ("party.exporter.tax_code",), ()),
    ("exporter_address", "Địa chỉ người xuất khẩu", "address", ("party.exporter.address",), ()),
    ("exporter_country_code", "Mã nước người xuất khẩu", "country", ("party.exporter.country_code",), ()),
    ("invoice_no", "Số hóa đơn", "id", ("document.doc_number",), (INVOICE,)),
    ("invoice_date", "Ngày hóa đơn", "date", ("document.issue_date",), (INVOICE,)),
    ("bill_of_lading_no", "Số vận đơn", "id", ("transport.waybill_no",), TRANSPORT + (INVOICE,)),
    ("transport_vessel", "Tên tàu", "vessel", ("transport.vessel",), TRANSPORT + (INVOICE,)),
    ("transport_voyage", "Số chuyến", "id", ("transport.voyage",), TRANSPORT + (INVOICE,)),
    ("cargo_arrival_date", "Ngày hàng đến (ETA)", "date", ("transport.arrival_date",), ARRIVAL),
    ("export_country_code", "Nước xuất khẩu", "country", ("transport.export_country_code",), ()),
    ("package_count", "Tổng số kiện", "number", ("transport.packages",), TRANSPORT),
    ("package_unit", "Đơn vị đóng gói", "package_unit", ("transport.package_unit",), TRANSPORT + (INVOICE,)),
    ("gross_weight", "Tổng trọng lượng cả bì", "mass", ("transport.gross_weight_kg",), TRANSPORT),
    ("gross_weight_unit", "Đơn vị trọng lượng cả bì", "unit", ("transport.gross_weight_unit",), TRANSPORT + (INVOICE,)),
    ("net_weight", "Tổng trọng lượng tịnh", "mass", ("transport.net_weight_kg",), TRANSPORT),
    ("container_count", "Số lượng container", "count", ("transport.container_count",), TRANSPORT),
    ("invoice_total", "Tổng trị giá hóa đơn", "number", ("totals.total_amount",), (INVOICE,)),
    ("invoice_currency", "Đồng tiền hóa đơn", "currency", ("totals.currency",), (INVOICE,)),
    ("payment_method", "Phương thức thanh toán", "payment", ("transport.payment_method", "payment.terms"), COMMERCIAL),
    ("invoice_terms", "Điều kiện giao hàng", "incoterm", ("transport.invoice_terms",), (INVOICE, "SALES_CONTRACT_PO")),
    ("container_no", "Số container", "containers", ("transport.container_no",), TRANSPORT),
    ("seal_no", "Số seal", "ids", ("transport.seal_no",), TRANSPORT),
    ("loading_port_code", "Cảng xếp hàng", "port", ("transport.loading_port",), TRANSPORT + (INVOICE,)),
    ("discharge_port_code", "Cảng dỡ hàng", "port", ("transport.discharge_port",), TRANSPORT + (INVOICE,)),
)

GOODS = (
    ("name", "Tên hàng", "description", "line.name"),
    ("description", "Mô tả hàng hóa", "description", "line.description"),
    ("hs_code", "Mã HS", "hs", "line.hs_code"),
    ("origin_country_code", "Nước xuất xứ", "country", "line.origin_country_code"),
    ("quantity_1", "Số lượng hàng", "number", "line.quantity"),
    ("quantity_1_unit", "Đơn vị tính", "unit", "line.unit"),
    ("unit_price", "Đơn giá hóa đơn", "number", "line.unit_price"),
    ("unit_price_currency", "Đồng tiền đơn giá", "currency", "line.currency"),
    ("invoice_amount", "Trị giá hóa đơn từng dòng", "number", "line.amount"),
)


@dataclass(frozen=True)
class Value:
    text: str
    locale: str | None = None
    unit: str | None = None
    page: int | None = None
    cell: str | None = None
    source: str | None = None
    reviewed: bool = False
    document_id: int | None = None
    section_id: int | None = None


def _value(text, **kwargs):
    if text is not None and folded(str(text)) not in PLACEHOLDERS:
        return Value(str(text).strip(), **kwargs)
    return None


def _canonical(value: Value, kind: str):
    raw = value.text
    if kind in {"number", "mass"}:
        number = parse_trade_decimal(raw, value.locale)
        if kind == "mass" and number is not None:
            unit = value.unit
            if not unit:
                suffix = re.search(r"([A-Za-z]+)\s*$", raw)
                unit = suffix[1] if suffix else None
            factor = MASS_FACTORS.get(_unit(unit)) if unit else None
            return number * factor if factor is not None else None
        return number
    if kind == "id":
        return re.sub(r"\s+", "", raw)
    if kind == "ids":
        return frozenset(re.sub(r"\s+", "", part) for part in re.split(r"[,;\n]+", raw) if part.strip())
    if kind == "containers":
        return frozenset(container_numbers(raw)) or None
    if kind == "company":
        return declaration_company_key(raw)
    if kind == "address":
        return declaration_address_key(raw) or None
    if kind == "vessel":
        return re.sub(r"^(?:M V|MV|MOTOR VESSEL) ", "", words(raw)) or None
    if kind == "payment":
        return payment_method_and_terms(raw)[0] or (words(raw) if re.fullmatch(r"[A-Z]{1,4}", raw.upper()) else None)
    if kind == "count":
        number = parse_trade_decimal(raw, value.locale)
        return number if number is not None and number >= 0 and number == number.to_integral_value() else None
    if kind == "date":
        return normalize_date(raw)
    if kind == "country":
        return normalize_country(raw)
    if kind == "currency":
        return normalize_currency(raw)
    if kind in {"unit", "package_unit"}:
        unit = unit_code(raw) or unit_code(_unit(raw)) or _unit(raw)
        if kind == "package_unit":
            return {"PP": "PIECE", "PCE": "PIECE", "PCS": "PIECE",
                    "PX": "PALLETS", "BE": "BUNDLES"}.get(unit, unit)
        return unit
    if kind == "incoterm":
        return frozenset(INCOTERMS.findall(folded(raw))) or None
    if kind == "hs":
        code = re.sub(r"[.\s]", "", raw)
        return code if re.fullmatch(r"\d{6,12}", code) else None
    if kind == "port":
        code = port_code(raw)
        if code:
            return code
        name = re.sub(r"\b(?:PORT(?: OF)?|CANG)\b", " ", _normalized_port(raw))
        name = re.sub(r"\b(?:HO ?CHI ?MINH(?: CITY)?|HCMC|HCM)\b", "HCMC", name)
        parts = name.split()
        if len(parts) > 1 and normalize_country(parts[-1]):
            parts.pop()
        if "HCMC" in parts:
            return ("HCMC", "".join(part for part in parts if part != "HCMC"))
        return "".join(parts) or None
    if kind == "description":
        return _description(raw)
    return words(raw)


def _choose(candidates, kind):
    if not candidates:
        return None
    available = [(rank, value) for rank, value in candidates
                 if (value is not None and _canonical(value, kind) is not None) or (value is None and rank[0])]
    if not available:
        return None
    rank = max(rank for rank, _ in available)
    values = [value for priority, value in available if priority == rank]
    if any(value is None for value in values):
        return None
    canonical = {_canonical(value, kind) for value in values}
    return values[0] if len(canonical) == 1 and None not in canonical else None


def _duplicate_goods_sources(fields):
    """Merge two readings of the same printed row only with shared numeric locations."""
    locations = defaultdict(dict)
    for field in fields:
        if (field.line_item_id and (field.bbox or field.cell_ref)
                and field.field_key in {"line.quantity", "line.unit_price", "line.amount"}):
            position = field.cell_ref or tuple(round(point, 5) for point in field.bbox)
            value = parse_trade_decimal(field.normalized_value, "period_decimal")
            if value is not None:
                location = (field.document_id, field.section_id, field.page, field.field_key, position, value)
                locations[field.line_item_id][field.field_key] = location

    duplicate_to_primary = {}
    seen = defaultdict(list)
    for item, by_key in locations.items():
        counts = Counter(candidate for location in by_key.values() for candidate in seen[location])
        candidates = [candidate for candidate, count in counts.items() if count >= 2]
        if len(candidates) == 1:
            duplicate_to_primary[item] = candidates[0]
        else:
            for location in by_key.values():
                seen[location].append(item)
    return duplicate_to_primary


async def shipment_values(session, shipment_id):
    snapshot = await load_consistent_snapshot(session, shipment_id)
    documents = {doc.id: doc for doc in snapshot.documents if doc.same_lot_confirmed is not False}
    changes = {}
    if snapshot.fields:
        changes = dict((await session.execute(
            select(FieldValueHistory.field_id, func.max(FieldValueHistory.created_at))
            .join(ExtractedField, ExtractedField.id == FieldValueHistory.field_id)
            .join(Document, ExtractedField.document_id == Document.id)
            .where(Document.shipment_id == shipment_id)
            .group_by(FieldValueHistory.field_id)
        )).all())
    resolved = (await session.scalars(select(ResolvedField).where(
        ResolvedField.shipment_id == shipment_id,
        ResolvedField.template_version == "tokhai_import_v1",
        ResolvedField.document_role == "BUSINESS_INPUT",
        ResolvedField.review_status.in_(("CONFIRMED", "USER_EDITED", "EDITED")),
        ResolvedField.state != "STALE_REVIEW",
    ))).all()

    fields = defaultdict(list)
    lines = defaultdict(lambda: defaultdict(list))
    duplicate_lines = _duplicate_goods_sources(snapshot.fields)
    for field in snapshot.fields:
        doc = documents.get(field.document_id)
        if doc is None:
            continue
        role = effective_type(snapshot, field, doc)
        if role in REFERENCE_DOC_TYPES or field.field_key.startswith(("declaration.", "goods.")):
            continue
        edited = field.review_status in {"CONFIRMED", "EDITED"}
        raw = field.normalized_value if edited else field.raw_value or field.normalized_value
        locale = "period_decimal" if edited or not field.raw_value else field.number_locale
        value = _value(raw, locale=locale, unit=field.unit, source=doc.filename, reviewed=edited,
                       document_id=doc.id, section_id=field.section_id, page=field.page, cell=field.cell_ref)
        changed = changes.get(field.id)
        priority = (edited, changed.isoformat() if changed else "", field.grounding_verified)
        if field.line_item_id:
            item_id = duplicate_lines.get(field.line_item_id, field.line_item_id)
            lines[(role, item_id)][field.field_key].append((priority, value))
        else:
            fields[field.field_key].append((role, priority, value, field.document_id, field.section_id))

    header = {}
    for name, _, kind, keys, roles in HEADER:
        options = []
        seller_options = []
        is_exporter = name.startswith("exporter_")
        is_party = name.startswith(("importer_", "exporter_"))
        alias_keys = HEADER_SOURCES.get(f"declaration.{name}", ()) if is_party else ()
        source_keys = (*keys, *alias_keys)
        if name.startswith("importer_"):
            source_keys = (*alias_keys, *keys)
        for key_index, key in enumerate(dict.fromkeys(source_keys)):
            for role, priority, value, doc_id, section_id in fields[key]:
                allowed = PARTY_SOURCES if key in alias_keys else roles
                if key.startswith("party.seller"):
                    allowed = COMMERCIAL
                if allowed and role not in allowed:
                    continue
                if is_party and (key in alias_keys or is_exporter) and not name.endswith("_name"):
                    party_name = header.get(name.split("_", 1)[0] + "_name")
                    source_role = ".".join(key.split(".")[:2])
                    source_name = _choose([(p, v) for _, p, v, d, s in fields[source_role]
                                           if (d, s) == (doc_id, section_id)], "company")
                    if (not party_name or not source_name
                            or _canonical(party_name, "company") != _canonical(source_name, "company")):
                        continue
                if kind == "mass" and value and not value.unit:
                    unit_key = key.removesuffix("_kg") + "_unit"
                    unit = _choose([(p, v) for _, p, v, d, s in fields[unit_key]
                                    if (d, s) == (doc_id, section_id)], "unit")
                    value = replace(value, unit=unit.text if unit else None)
                entry = ((priority[0], priority[1], -key_index,
                          -allowed.index(role) if allowed else 0, priority[2]), value)
                options.append(entry)
                if is_exporter and key.startswith("party.seller") and value is not None:
                    seller_options.append(entry)
        # A regulatory document can name a different exporter for its own purpose.
        # Use Seller for the commercial identity when the shipment contains that evidence.
        if seller_options:
            options = seller_options
        key = f"declaration.{name}"
        for row in resolved:
            if row.target_key == key:
                options.append(((True, row.updated_at.isoformat(), 0, 0, True),
                                _value(row.value, locale="period_decimal", unit=row.unit,
                                       source="Dữ liệu lô hàng đã rà soát", reviewed=True)))
        header[name] = _choose(options, kind)
    if (bill := header.get("bill_of_lading_no")) and bill.document_id is not None:
        issue_dates = [(priority, value) for role, priority, value, doc_id, section_id in fields["document.issue_date"]
                       if role == BILL and (doc_id, section_id) == (bill.document_id, bill.section_id)]
        header["bill_issue_date"] = _choose(issue_dates, "date")

    reviewed_by_id = {row.id: row for row in resolved if row.target_key.startswith("goods.")}
    if reviewed_by_id:
        evidence = (await session.execute(
            select(DeclarationFieldSource.resolved_field_id, ExtractedField.line_item_id)
            .join(ExtractedField, ExtractedField.id == DeclarationFieldSource.source_field_id)
            .join(Document, ExtractedField.document_id == Document.id)
            .where(Document.shipment_id == shipment_id, DeclarationFieldSource.resolved_field_id.in_(reviewed_by_id),
                   ExtractedField.line_item_id.is_not(None))
        )).all()
        item_ids = defaultdict(set)
        for field_id, item_id in evidence:
            item_ids[field_id].add(duplicate_lines.get(item_id, item_id))
        source_keys = {key: source for key, _, _, source in GOODS}
        for field_id, ids in item_ids.items():
            if len(ids) != 1:
                continue
            row = reviewed_by_id[field_id]
            source = source_keys.get(row.target_key.rsplit(".", 1)[-1])
            if source:
                for (role, item_id), line_fields in lines.items():
                    if item_id in ids:
                        line_fields[source].append(((True, row.updated_at.isoformat(), True),
                                                    _value(row.value, locale="period_decimal", unit=row.unit,
                                                           source="Dữ liệu dòng hàng đã rà soát", reviewed=True)))

    by_role = defaultdict(list)
    for (role, _), fields_in_line in lines.items():
        values = {key: _choose(fields_in_line[source], kind) for key, _, kind, source in GOODS}
        if role != INVOICE:
            for key in ("unit_price", "unit_price_currency", "invoice_amount"):
                values[key] = None
        values["private_management_code"] = _choose(fields_in_line["line.sku"], "id")
        values["price_unit"] = _choose(fields_in_line["line.price_unit"], "unit")
        values["price_base"] = _choose(fields_in_line["line.price_base_quantity"], "number")
        if role == INVOICE and not values["unit_price_currency"]:
            values["unit_price_currency"] = header.get("invoice_currency")
        if values["description"] or values["name"] or values["private_management_code"]:
            by_role[role].append(values)
    goods = by_role[INVOICE] or by_role[PACKING]
    # Attach supporting facts only when the source row has a unique counterpart.
    for role in (PACKING, "CERTIFICATE_OF_ORIGIN", BILL, "ARRIVAL_NOTICE", "DELIVERY_ORDER"):
        if role == PACKING and not by_role[INVOICE]:
            continue
        for primary, supporting in _line_pairs(goods, by_role[role])[0]:
            for key in ("name", "hs_code", "origin_country_code"):
                value = supporting.get(key)
                present = primary.get(key)
                if value and (not present or (value.reviewed and not present.reviewed)):
                    primary[key] = value
            if role == PACKING and supporting.get("quantity_1") and supporting.get("quantity_1_unit"):
                if not primary.get("quantity_1"):
                    primary["quantity_1"] = supporting["quantity_1"]
                    primary["quantity_1_unit"] = supporting["quantity_1_unit"]
    return header, goods


def declaration_values(rows, *, excel=False):
    numeric_keys = {f"declaration.{key}" for key, _, kind, _, _ in HEADER if kind in {"number", "mass"}}
    numeric_keys |= {"goods.quantity_1", "goods.quantity_2", "goods.unit_price", "goods.invoice_amount"}
    locale = infer_trade_locale(row.raw_value for row in rows if row.field_key in numeric_keys)
    headers = defaultdict(list)
    goods = defaultdict(lambda: defaultdict(list))
    for row in rows:
        if not row.raw_value:
            continue
        if excel and not row.cell_ref:
            continue
        if row.provenance_type == "TEXT_LAYER" and not row.grounding_verified:
            continue
        value = _value(row.raw_value, locale=row.number_locale or locale, unit=row.unit,
                       page=row.page, cell=row.cell_ref)
        if value is None:
            continue
        key = row.field_key.split(".", 1)[1]
        if row.field_key.startswith("declaration."):
            headers[key].append(((bool(row.grounding_verified),), value))
        elif row.field_key.startswith("goods.") and row.line_index is not None:
            goods[row.line_index][key].append(((bool(row.grounding_verified),), value))
    header = {key: _choose(headers[key], "number" if kind == "mass" else kind)
              for key, _, kind, _, _ in HEADER}
    for key in ("net_weight_unit", "loading_port_name", "discharge_port_name"):
        header[key] = _choose(headers[key], "text")
    for key in ("loading_port", "discharge_port"):
        header[f"{key}_code"] = header[f"{key}_code"] or header[f"{key}_name"]
    if (payment := header["payment_method"]) and _canonical(payment, "payment") == "KC":
        methods = []
        for key in ("valuation_shipper_note", "note"):
            for _, note in headers[key]:
                match = re.search(
                    r"(?:PH[ƯU][ƠO]NG TH[ỨU]C THANH TO[ÁA]N|PAYMENT METHOD)\s*[:：]\s*(.{1,100})",
                    note.text, re.I,
                )
                if match and (method := payment_method_and_terms(match[1])[0]):
                    methods.append((method, note))
        if len({method for method, _ in methods}) == 1:
            method, note = methods[0]
            header["payment_detail"] = replace(note, text=method)
    for key in ("gross_weight", "net_weight"):
        if (value := header[key]) and (unit := header[f"{key}_unit"]):
            header[key] = replace(value, unit=unit.text)
    goods_rows = []
    for values in goods.values():
        line = {key: _choose(values[key], kind) for key, _, kind, _ in GOODS}
        for key, kind in (("private_management_code", "id"), ("quantity_2", "number"),
                          ("quantity_2_unit", "unit"), ("unit_price_unit", "unit"), ("origin_country_name", "country")):
            line[key] = _choose(values[key], kind)
        line["origin_country_code"] = line["origin_country_code"] or line["origin_country_name"]
        if any(line.values()):
            goods_rows.append(line)
    return header, goods_rows


def _same(left, right, key, kind):
    return bool(left.get(key) and right.get(key) and
                (value := _canonical(left[key], kind)) is not None and value == _canonical(right[key], kind))


def _line_pairs(left, right, *, same_invoice=False):
    def score(a, b):
        money = same_invoice and all(_same(a, b, key, kind) for key, kind in (
            ("quantity_1", "number"), ("quantity_1_unit", "unit"),
            ("invoice_amount", "number"), ("unit_price_currency", "currency"),
        ))
        return (4 * _same(a, b, "private_management_code", "id")
                + 2 * _same(a, b, "description", "description")
                + 2 * _same(a, b, "name", "description")
                + _same(a, b, "hs_code", "hs") + 2 * money)

    remaining = set(range(len(left)))
    pending = set(range(len(right)))
    pairs = []
    scores = {(i, j): confidence for i in remaining for j in pending
              if (confidence := score(left[i], right[j])) > 0}
    while scores:
        left_best = defaultdict(int)
        right_best = defaultdict(int)
        for (i, j), confidence in scores.items():
            left_best[i] = max(left_best[i], confidence)
            right_best[j] = max(right_best[j], confidence)
        left_counts = Counter(i for (i, j), confidence in scores.items() if confidence == left_best[i])
        right_counts = Counter(j for (i, j), confidence in scores.items() if confidence == right_best[j])
        unique = [(i, j) for (i, j), confidence in scores.items()
                  if confidence == left_best[i] == right_best[j] and left_counts[i] == right_counts[j] == 1]
        if not unique:
            break
        for i, j in sorted(unique):
            remaining.remove(i)
            pending.remove(j)
            pairs.append((left[i], right[j]))
        scores = {(i, j): confidence for (i, j), confidence in scores.items() if i in remaining and j in pending}
    skipped = sum(bool(left[i].get(key)) for i in remaining for key, _, _, _ in GOODS)
    skipped += sum(bool(right[j].get(key)) for j in pending for key, _, _, _ in GOODS)
    return pairs, skipped


def _bill_reference_match(a, b, issued):
    if not (a and b and issued and a.source == issued.source):
        return False
    try:
        day = date.fromisoformat(normalize_date(issued.text) or "")
    except ValueError:
        return False
    original, declared = _canonical(a, "id"), _canonical(b, "id")
    return bool(original and declared == day.strftime("%d%m%y") + original)


def _price_rounds_to_invoice(invoice, declared):
    left, right = (_canonical(value, "number") for value in (invoice, declared))
    if left is None or right is None or left == right or left <= 0 or right <= 0:
        return False
    precision = left.as_tuple().exponent
    if precision >= 0 or right.as_tuple().exponent >= precision:
        return False
    with localcontext() as context:
        context.prec = max(context.prec, len(left.as_tuple().digits), len(right.as_tuple().digits)) + 1
        return right.quantize(Decimal(1).scaleb(precision), rounding=ROUND_HALF_UP) == left


def _description_has_declared_details(a, b, same_quantity_and_value):
    if not (a and b and same_quantity_and_value):
        return False
    x, y = (_canonical(item, "description") for item in (a, b))
    if not x or not y or x == y:
        return False
    if re.search(rf"(?<!\w){re.escape(x)}(?!\w)", y) or re.search(rf"(?<!\w){re.escape(y)}(?!\w)", x):
        return True
    # Different-language descriptions need review unless a more specific identity is available.
    return any(unicodedata.category(c).startswith("L") and not c.isascii() for c in a.text) != any(
        unicodedata.category(c).startswith("L") and not c.isascii() for c in b.text
    )


def compare(shipment, declaration):
    left, left_lines = shipment
    right, right_lines = declaration
    result = {"compared": 0, "matched": 0, "mismatched": 0, "review_count": 0, "skipped": 0,
              "matches": [], "differences": [], "needs_review": [], "skip_details": []}

    def check(label, a, b, kind, comparable=True, reason=None, *, match_note=None, review_note=None):
        if not a and not b:
            return
        x = _canonical(a, kind) if a else None
        y = _canonical(b, kind) if b else None
        if not comparable or x is None or y is None:
            result["skipped"] += 1
            if not reason:
                if not a:
                    reason = "Chưa có giá trị phù hợp trong dữ liệu lô hàng."
                elif not b:
                    reason = "Chưa đọc được giá trị tương ứng trên tờ khai."
                else:
                    reason = "Hai giá trị chưa đủ căn cứ để đối chiếu cùng đơn vị hoặc phạm vi."
            result["skip_details"].append({
                "label": label, "reason": reason, "shipment_value": a.text if a else None,
                "declaration_value": b.text if b else None, "page": b.page if b else None,
                "cell_ref": b.cell if b else None,
            })
            return
        result["compared"] += 1
        evidence = {
            "label": label, "shipment_value": a.text, "declaration_value": b.text,
            "page": b.page, "cell_ref": b.cell, "shipment_source": a.source,
        }
        if x == y or match_note:
            result["matched"] += 1
            result["matches"].append({**evidence, "reason": match_note} if match_note else evidence)
            return
        if review_note:
            result["review_count"] += 1
            result["needs_review"].append({**evidence, "reason": review_note})
            return
        result["mismatched"] += 1
        result["differences"].append({
            **evidence, "reason": f"Kiểm tra lại {label.lower()} trên hai nguồn.",
        })

    for key, label, kind, _, _ in HEADER:
        a, b = left.get(key), right.get(key)
        comparable = True
        if kind == "port" and a and b and bool(port_code(a.text)) != bool(port_code(b.text)):
            port_name = right.get(key.replace("_code", "_name")) if not port_code(a.text) else None
            comparable = port_name is not None
            b = port_name or b
        if key == "package_count" and left.get("package_unit") and right.get("package_unit"):
            comparable = _same(left, right, "package_unit", "package_unit")
        if key == "transport_voyage" and left.get("transport_vessel") and right.get("transport_vessel"):
            comparable = _same(left, right, "transport_vessel", "vessel")
        skip_reason = None
        match_note = None
        if key == "export_country_code" and a and not b and right.get("exporter_country_code"):
            skip_reason = ("Tờ khai có mã nước trong mục Người xuất khẩu. Không có mục Nước xuất khẩu "
                           "riêng để đối chiếu với thông tin vận chuyển.")
        if key == "bill_of_lading_no" and _bill_reference_match(a, b, left.get("bill_issue_date")):
            match_note = f"Tờ khai ghi ngày phát hành {left['bill_issue_date'].text} trước số vận đơn gốc."
        if key == "package_count" and not comparable:
            skip_reason = "Hai bên ghi số kiện theo đơn vị khác nhau. Kiểm tra cùng loại kiện trước khi so sánh số lượng."
        if key == "payment_method" and a and b:
            if _canonical(b, kind) == "KC" and (detail := right.get("payment_detail")):
                b = replace(detail, text=f"{b.text} · {detail.text}")
                if _canonical(a, kind) == _canonical(detail, kind):
                    match_note = f"Mã KC. Phần ghi chi tiết trên tờ khai xác nhận {detail.text}."
            # A coded "other" requires explicit payment details.
            comparable = bool(_canonical(a, kind) == _canonical(b, kind) or
                              (payment_method_and_terms(a.text)[0] and payment_method_and_terms(b.text)[0]))
            if not comparable:
                skip_reason = "Mã phương thức thanh toán và cách ghi trên chứng từ chưa đủ căn cứ để quy về cùng phương thức."
        if key == "invoice_total" and left.get("invoice_currency") and right.get("invoice_currency"):
            comparable = _same(left, right, "invoice_currency", "currency")
        check(label, a, b, kind, comparable, skip_reason, match_note=match_note)
    pairs, unmatched = _line_pairs(left_lines, right_lines, same_invoice=_same(left, right, "invoice_no", "id"))
    result["skipped"] += unmatched
    if unmatched:
        result["skip_details"].append({"label": f"{unmatched} trường thuộc các dòng hàng chưa ghép được",
                                       "reason": "Chưa xác định được dòng hàng tương ứng giữa hai bên."})
    for a, b in pairs:
        if not _same(a, b, "quantity_1_unit", "unit") and a.get("quantity_1_unit") and b.get("quantity_2_unit"):
            if _canonical(a["quantity_1_unit"], "unit") == _canonical(b["quantity_2_unit"], "unit"):
                b = {**b, "quantity_1": b.get("quantity_2"), "quantity_1_unit": b["quantity_2_unit"]}
        subject = b.get("name") or a.get("name") or a.get("description") or b.get("description")
        same_quantity_and_value = all(_same(a, b, key, kind) for key, kind in (
            ("quantity_1", "number"), ("quantity_1_unit", "unit"),
            ("invoice_amount", "number"), ("unit_price_currency", "currency"),
        ))
        for key, label, kind, _ in GOODS:
            comparable = True
            skip_reason = None
            match_note = None
            review_note = None
            if key == "description" and _description_has_declared_details(a.get(key), b.get(key), same_quantity_and_value):
                review_note = "Dòng hàng có cùng lượng, đơn vị, trị giá và đồng tiền. Đối chiếu phần mô tả khác ngôn ngữ hoặc chi tiết bổ sung trên tờ khai."
            if key == "hs_code":
                comparable = bool(a.get(key) and a[key].reviewed)
                if a.get(key) and not comparable:
                    skip_reason = "Mã HS trong ImportDoc AI chưa được xác nhận."
            if key == "quantity_1":
                comparable = _same(a, b, "quantity_1_unit", "unit")
            if key == "unit_price":
                price_unit = a.get("price_unit") or a.get("quantity_1_unit")
                other_unit = b.get("unit_price_unit")
                base = a.get("price_base")
                left_currency = a.get("unit_price_currency") or left.get("invoice_currency")
                right_currency = b.get("unit_price_currency") or right.get("invoice_currency")
                comparable = bool(price_unit and other_unit and left_currency and right_currency
                                  and _canonical(price_unit, "unit") == _canonical(other_unit, "unit")
                                  and _canonical(left_currency, "currency") is not None
                                  and _canonical(left_currency, "currency") == _canonical(right_currency, "currency")
                                  and (not base or _canonical(base, "number") == 1))
                if comparable and same_quantity_and_value and a.get(key) and b.get(key) and _price_rounds_to_invoice(a[key], b[key]):
                    match_note = "Khớp theo số chữ số thập phân in trên hóa đơn. Số lượng và trị giá dòng cũng khớp."
            if key == "invoice_amount":
                left_currency = a.get("unit_price_currency") or left.get("invoice_currency")
                right_currency = b.get("unit_price_currency") or right.get("invoice_currency")
                if left_currency and right_currency:
                    currency = _canonical(left_currency, "currency")
                    comparable = currency is not None and currency == _canonical(right_currency, "currency")
            check(f"{label} · {subject.text}" if subject else label, a.get(key), b.get(key),
                  kind, comparable, skip_reason, match_note=match_note, review_note=review_note)
    return result
