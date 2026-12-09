from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from itertools import combinations

from .consistency_groups import (
    BILL_KEYS, Evidence, Link, Source, company, confirmed_separate, container_numbers,
    folded, group_sources, identifier, identifiers, port_code, words,
)
from .consistency_matrix import (
    BILL, BUNDLE_MBF_RULE, CONTRACT, CUSTOMS, FOCUSED_PAIRS, GOODS, HEADER_RULES, INVOICE, INSURANCE, LINE_RULES,
    MANIFEST, NOTICE, PACKING, PARTY_RULES, TRANSPORT, Rule,
)
from .consistency_text import Address, address, payment_method_and_terms, payment_terms_text
from .normalize import normalize_country, normalize_currency, normalize_date, normalize_unit, parse_trade_decimal
from .transport_volume import split_volume

MATCH, MISMATCH, MISSING, VERIFY = "MATCH", "MISMATCH", "MISSING", "VERIFY"
NOT_APPLICABLE = "NOT_APPLICABLE"
MASS_FACTORS = {
    "KG": Decimal(1), "KGM": Decimal(1), "T": Decimal(1000), "MT": Decimal(1000), "TNE": Decimal(1000),
    "G": Decimal("0.001"), "LB": Decimal("0.45359237"), "LBS": Decimal("0.45359237"),
}
PACKAGE_UNITS = {
    "CTN": "CARTONS", "CTNS": "CARTONS", "CARTON": "CARTONS", "CT": "CARTONS",
    "PLT": "PALLETS", "PALLET": "PALLETS", "PCE": "PCS", "PC": "PCS",
    "PK": "PACKAGES", "PKG": "PACKAGES", "PKGS": "PACKAGES", "PACKAGE": "PACKAGES",
    "SET": "SETS", "BOX": "BOXES", "BAG": "BAGS",
}
VOLUME_UNITS = {"CFT": "FT3", "L": "LTR", "LITRE": "LTR", "LITRES": "LTR", "LITER": "LTR", "LITERS": "LTR"}
VOLUME_FACTORS = {"M3": Decimal(1), "FT3": Decimal("0.028316846592"), "LTR": Decimal("0.001")}
VOLUME_TOLERANCE = Decimal("0.01")
INCOTERMS = re.compile(r"\b(EXW|FCA|CPT|CIP|DAP|DPU|DDP|FAS|FOB|CFR|CIF|DAT)\b")
AMBIGUOUS_DATE = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-]\d{4}$")
NUMERIC_KINDS = {"number", "mass", "volume", "packages", "money", "line_quantity", "price", "price_basis",
                 "goods_quantity", "line_packages", "line_mass", "line_volume", "payment_amount", "insured_amount"}


@dataclass(frozen=True)
class Fact:
    value: object
    evidence: tuple[Evidence, ...]
    ambiguous: bool = False

    @property
    def trusted(self) -> bool:
        return bool(self.evidence) and all(e.trusted for e in self.evidence)


@dataclass
class Check:
    rule: str
    title: str
    status: str
    severity: str
    reason: str
    action: str
    group_id: str | None
    sources: tuple[Source, ...]
    evidence: tuple[Evidence, ...] = ()
    calculated_value: str | None = None
    comparison_values: dict[str, str] | None = None
    subject: str | None = None

    def metadata(self) -> dict:
        return {
            "field_key": self.rule, "label": self.title, "status": self.status,
            "recommendation": self.action, "group_id": self.group_id,
            "sources": [source.as_dict() for source in self.sources],
            "calculated_value": self.calculated_value,
            "comparison_values": self.comparison_values,
            "subject": self.subject,
            "scope": ("INTERNAL" if len(self.sources) <= 1 else
                      "WITHIN_FILE" if len({source.document_id for source in self.sources}) == 1 else "ACROSS_FILES"),
        }


def _decimal(e: Evidence) -> Decimal | None:
    return parse_trade_decimal(e.value, e.value_locale)


def _date(e: Evidence) -> date | None:
    raw = e.value or ""
    match = AMBIGUOUS_DATE.fullmatch(raw)
    if match and int(match[1]) <= 12 and int(match[2]) <= 12 and match[1] != match[2] and e.review_status not in {"CONFIRMED", "EDITED"}:
        return None
    try:
        return date.fromisoformat(normalize_date(raw) or "")
    except ValueError:
        return None


def _unit(value: str) -> str:
    raw = folded(value)
    normalized = folded(normalize_unit(value) or value)
    # A bare 'ton' is ambiguous across jurisdictions and remains incomparable.
    if raw in {"TON", "TONS"}:
        return raw
    return PACKAGE_UNITS.get(normalized, normalized)


def _description(value: str) -> str:
    name = words(value)
    return re.sub(r"\bKD\b", "KILN DRIED", name) if re.search(r"\b(?:LUMBER|WOOD|TIMBER)\b", name) else name


def _normalized_port(value: str) -> str:
    name = unicodedata.normalize("NFD", words(value).replace("Đ", "D"))
    return port_code(value) or "".join(char for char in name if not unicodedata.combining(char))


def _canonical(e: Evidence, kind: str):
    value = e.value or ""
    if kind in NUMERIC_KINDS:
        return _decimal(e)
    if kind in {"date", "scheduled", "instrument_date"}:
        return _date(e)
    if kind in {"id", "waybill", "seal"}:
        return identifiers(value)
    if kind == "containers":
        return container_numbers(value)
    if kind in {"currency", "settlement_currency"}:
        return None if folded(value) in {"DOLLAR", "DOLLARS", "$"} else normalize_currency(value)
    if kind == "unit":
        return _unit(value)
    if kind == "incoterm":
        return set(INCOTERMS.findall(folded(value)))
    if kind == "hs":
        hs = re.sub(r"[.\s-]", "", value)
        return hs if re.fullmatch(r"\d{6,12}", hs) else None
    if kind == "origin":
        return normalize_country(value)
    if kind == "party":
        return company(value)
    if kind == "party_address":
        location = address(value)
        return location if location.base else None
    if kind == "vessel":
        return re.sub(r"^(?:M V|MV|MOTOR VESSEL) ", "", words(value)) or None
    if kind == "voyage":
        return identifier(value) or None
    if kind == "port":
        return _normalized_port(value)
    if kind == "description":
        return _description(value)
    if kind == "payment_method":
        return payment_method_and_terms(value)[0]
    if kind == "payment_terms":
        method, terms = payment_method_and_terms(value)
        return terms if method else payment_terms_text(value)
    return words(value)


def fact(rows: list[Evidence], kind: str) -> Fact:
    present = [e for e in rows if e.value]
    if not present:
        return Fact(None, tuple(rows[:1]))
    trusted = [e for e in present if e.trusted]
    # Container lists can be spread over pages and lines, so retain unverified
    # members as evidence instead of silently shrinking a list to its verified subset.
    selected = present if kind == "containers" else (trusted or present)
    values = [_canonical(e, kind) for e in selected]
    if kind == "containers":
        result = set().union(*(v for v in values if isinstance(v, set)))
        return Fact(frozenset(result) if result else None, tuple(selected), not result)
    if not all(v is not None and v != set() for v in values):
        return Fact(None, tuple(selected), True)
    if kind == "party_address":
        bases = {value.base for value in values}
        codes = {value.postal_code for value in values if value.postal_code}
        if len(bases) == 1 and len(codes) <= 1:
            return Fact(Address(next(iter(bases)), next(iter(codes), None)), tuple(selected))
    first = values[0]
    if any(v != first for v in values[1:]):
        return Fact(None, tuple(selected), True)
    return Fact(frozenset(first) if isinstance(first, set) else first, tuple(selected[:1]))


def header(source: Source, key: str, kind: str = "text") -> Fact:
    if kind == "payment_terms":
        explicit = [e for e in source.evidence(key) if e.value and _canonical(e, kind)]
        legacy = [e for e in source.evidence("transport.payment_method") if e.value and payment_method_and_terms(e.value)[1]]
        return fact(explicit or legacy, kind)
    if kind == "payment_method":
        explicit = [e for e in source.evidence(key) if e.value]
        from_terms = [e for e in source.evidence("payment.terms") if e.value and payment_method_and_terms(e.value)[0]]
        return fact(explicit or from_terms, kind)
    result = fact(source.evidence(key), kind)
    if source.doc_type == INVOICE and result.value is None and not result.ambiguous:
        mapped = {"payment.amount": "totals.total_amount", "payment.currency": "totals.currency"}.get(key)
        if mapped:
            return fact(source.evidence(mapped), kind)
    return result


def _packing_volume_total(source: Source) -> Fact | None:
    """Sum separately labelled bundle pages only for a complete, disjoint container list."""
    if source.doc_type != PACKING:
        return None
    volumes = [e for e in source.evidence("transport.volume_cbm") if e.value]
    bundle_pages = {e.page for e in source.evidence("packing.bundle_order_no") if e.value and e.page is not None}
    if len(bundle_pages) < 2 or {e.page for e in volumes} != bundle_pages:
        return None
    containers = set()
    proof: list[Evidence] = []
    total = Decimal(0)
    for page in sorted(bundle_pages):
        value = _volumes([e for e in volumes if e.page == page], source.evidence("transport.volume_unit"))
        box = fact([e for e in source.evidence("transport.container_no") if e.page == page], "containers")
        if (not isinstance(value.value, Decimal) or value.value < 0
                or not isinstance(box.value, frozenset) or len(box.value) != 1 or containers & box.value):
            return None
        containers.update(box.value)
        total += value.value
        proof.extend(value.evidence + box.evidence)
    if containers != source.values("transport.containers", container_numbers):
        return None
    return Fact(total, tuple(proof))


def _volumes(rows: list[Evidence], units: list[Evidence]) -> Fact:
    present = [row for row in rows if row.value]
    if not present:
        return Fact(None, ())
    verified = [row for row in present if row.review_status in {"CONFIRMED", "EDITED"}]
    measured: list[Fact] = []
    for row in verified or present:
        on_page = [unit for unit in units if unit.page == row.page and unit.value]
        explicit = fact(on_page or (units if row.page is None else [unit for unit in units if unit.page is None]), "unit")
        number, inline = split_volume(row.value)
        # A unit recovered from the source cell takes precedence over a unit that only has a document-level label.
        recovered = row.unit or inline
        unit = _unit(recovered) if recovered else explicit.value
        unit = VOLUME_UNITS.get(unit, unit)
        factor = VOLUME_FACTORS.get(unit)
        amount = parse_trade_decimal(number, row.value_locale)
        measured.append(Fact(amount * factor if amount is not None and amount >= 0 and factor is not None else None,
                             (row,) + explicit.evidence, amount is None or amount < 0 or (not recovered and explicit.ambiguous)))
    first = measured[0]
    if any(other.ambiguous or other.value != first.value for other in measured):
        return Fact(None, tuple(e for value in measured for e in value.evidence), True)
    return first


def _container_total(source: Source, scope: Fact, read) -> Fact | None:
    if source.doc_type not in TRANSPORT | {PACKING} or not scope.value or not source.lines:
        return None
    count = header(source, "transport.container_count", "number")
    if count.ambiguous or (count.value is not None and count.value != len(scope.value)):
        return None
    listed = header(source, "transport.container_no", "containers")
    if listed.value != scope.value and count.value is None:
        return None
    per_box: dict[str, Fact] = {}
    pages_by_box: dict[str, set[int | None]] = defaultdict(set)
    for row in source.lines.values():
        box = fact(row.get("line.container_no", []), "containers")
        value = read(row)
        if box.value is None or len(box.value) != 1 or value.value is None:
            return None
        container, = box.value
        page = value.evidence[0].page
        previous = per_box.get(container)
        if previous and (not page or None in pages_by_box[container] or page in pages_by_box[container]
                         or previous.value != value.value):
            return None
        pages_by_box[container].add(page)
        current = Fact(value.value, value.evidence + box.evidence)
        if previous is None or (current.trusted and not previous.trusted):
            per_box[container] = current
    if per_box.keys() != scope.value:
        return None
    repeated = next((pages for pages in pages_by_box.values() if len(pages) > 1), None)
    if repeated and any(pages != repeated for pages in pages_by_box.values()):
        return None
    return Fact(sum((value.value for value in per_box.values()), Decimal(0)),
                tuple(e for value in per_box.values() for e in value.evidence))


def _container_volume_total(source: Source, scope: Fact) -> Fact | None:
    return _container_total(source, scope, lambda row: _volumes(row.get("line.volume", []), row.get("line.volume_unit", [])))


def _measure(source: Source, value: Fact, unit_key: str) -> Fact:
    explicit = header(source, unit_key, "unit")
    # Legacy unit columns on *_kg were automatically written as kg even when
    # the raw label did not say so. A real printed unit is required.
    units = explicit.value
    if units is None:
        raw = value.evidence[0].raw or "" if value.evidence else ""
        match = re.search(r"\b(kgm|kgs?|mt|tne|lbs?|g)\b", raw, re.I)
        units = _unit(match[1]) if match else None
    factor = MASS_FACTORS.get(units)
    return Fact(value.value * factor if factor is not None else None, value.evidence + explicit.evidence,
                explicit.ambiguous or (units is not None and factor is None))


def _currency(source: Source, row: dict | None) -> Fact:
    value = fact(row.get("line.currency", []), "currency") if row is not None else Fact(None, ())
    return header(source, "totals.currency", "currency") if value.value is None and not value.ambiguous else value


def _unit_at(source: Source, row: dict | None, key: str) -> Fact:
    return fact(row.get("line.unit", []), "unit") if row is not None else header(source, key, "unit")


def _price_unit(row: dict | None, quantity_unit: Fact) -> Fact:
    explicit = fact((row or {}).get("line.price_unit", []), "unit")
    return explicit if explicit.value is not None or explicit.ambiguous else quantity_unit


def _same(a: Fact, b: Fact) -> bool:
    return a.value is not None and a.value == b.value and not a.ambiguous and not b.ambiguous


def _same_scope(a: Source, b: Source, link: Link | None, rule: Rule, row_left: dict | None) -> bool:
    if not link or link.scope in {"RELATED", "CONTRACT", "CONTAINERS"}:
        return False
    containers_a = header(a, "transport.containers", "containers")
    containers_b = header(b, "transport.containers", "containers")
    if (
        isinstance(containers_a.value, frozenset) and isinstance(containers_b.value, frozenset)
        and containers_a.value != containers_b.value
        and rule.kind in {"mass", "volume", "packages", "line_quantity", "number", "money",
                          "goods_quantity", "line_packages", "line_mass", "line_volume"}
    ):
        return False
    if rule.kind in {"money", "currency"} and row_left is None:
        return _same(header(a, "invoice.identity", "id"), header(b, "invoice.identity", "id"))
    return True


def _money_tolerance(currency: str | None) -> Decimal:
    if currency in {"VND", "JPY", "KRW", "CLP"}:
        return Decimal(1)
    if currency in {"BHD", "KWD", "OMR", "TND", "JOD"}:
        return Decimal("0.001")
    return Decimal("0.01")


def _outcome(rule: Rule, left: Source, right: Source, a: Fact, b: Fact, group: str,
             status: str, reason: str, *, extra: tuple[Evidence, ...] = (), verify_risk: str = "WARNING") -> Check:
    severity = rule.severity if status == MISMATCH else (verify_risk if status == VERIFY else "INFO")
    def rendered(value) -> str:
        return ", ".join(sorted(value)) if isinstance(value, frozenset) else format(value, "f") if isinstance(value, Decimal) else str(value)

    normalized = {s.key: rendered(f.value) for s, f in ((left, a), (right, b)) if f.value is not None}
    for source_id in normalized:
        if rule.kind in {"mass", "line_mass"} and status in {MATCH, MISMATCH}:
            normalized[source_id] += " kg"
        if rule.kind == "volume" or (rule.kind == "line_volume" and status in {MATCH, MISMATCH}):
            normalized[source_id] += " m³"
    return Check(rule.field, rule.label, status, severity, reason, {
        MISMATCH: "Đối chiếu giá trị trên hai bản gốc cùng phạm vi và yêu cầu bên phát hành sửa hoặc xác nhận.",
        VERIFY: "Mở chứng từ nguồn, xác nhận phạm vi, đơn vị và giá trị đọc được trước khi xử lý.",
        MISSING: "Kiểm tra trường trên bản gốc hoặc bổ sung chứng từ có thông tin tương ứng.",
        MATCH: "",
        NOT_APPLICABLE: "Đối chiếu phạm vi, đơn vị hoặc vai trò nếu có thông tin bổ sung.",
    }[status], group, (left, right), a.evidence + b.evidence + extra, comparison_values=normalized)


def _context(rule: Rule, a: Source, b: Source, left_row: dict | None, right_row: dict | None) -> tuple[str | None, tuple[Evidence, ...]]:
    kind = rule.kind
    if kind in {"party_attribute", "party_address"}:
        key = rule.field.rsplit(".", 1)[0]
        if not _same(header(a, key, "party"), header(b, key, "party")):
            return "Chưa xác định hai giá trị thuộc cùng pháp nhân và vai trò.", ()
    if rule.field == "invoice.date":
        if not _same(header(a, "invoice.identity", "id"), header(b, "invoice.identity", "id")):
            return "Chưa xác định ngày tham chiếu thuộc cùng số hóa đơn.", ()
    if kind == "named_place" and not _same(header(a, "transport.invoice_terms", "incoterm"), header(b, "transport.invoice_terms", "incoterm")):
        return "Cần xác định cùng điều kiện Incoterms trước khi so địa điểm đã nêu.", ()
    if kind == "seal":
        if left_row is None:
            left_ids, right_ids = header(a, "transport.containers", "containers"), header(b, "transport.containers", "containers")
        else:
            left_ids = fact(left_row.get("line.container_no", []), "containers")
            right_ids = fact((right_row or {}).get("line.container_no", []), "containers")
        if not _same(left_ids, right_ids) or len(left_ids.value) != 1:
            return "Chưa ghép được số seal với đúng một container chung.", left_ids.evidence + right_ids.evidence
    return None, ()


def _volume_total(source: Source, scope: Fact) -> tuple[Fact, bool]:
    if packing := _packing_volume_total(source):
        return packing, True
    printed = _volumes(source.evidence("transport.volume_cbm"), source.evidence("transport.volume_unit"))
    calculated = _container_volume_total(source, scope)
    if not calculated:
        return printed, False
    if printed.value is None and not printed.ambiguous:
        return calculated, True
    if printed.value is not None and abs(printed.value - calculated.value) > VOLUME_TOLERANCE:
        return Fact(None, printed.evidence + calculated.evidence, True), False
    return printed, False


_WEIGHT_SUFFIX = re.compile(r"\s*(KGM|KGS?|TNE|MT|T|LBS?|G)\s*$", re.I)


def _gross_reading(value: Evidence, units: list[Evidence]) -> Fact:
    raw = value.value or ""
    match = _WEIGHT_SUFFIX.search(raw)
    unit_rows = [unit for unit in units if unit.page == value.page or unit.page is None]
    unit = fact(unit_rows or units, "unit")
    factor = MASS_FACTORS.get(_unit(match[1]) if match else unit.value)
    number = parse_trade_decimal(raw[:match.start()] if match else raw, value.value_locale)
    return Fact(number * factor if number is not None and number >= 0 and factor is not None else None,
                (value,) + (() if match else unit.evidence), number is None or unit.ambiguous and not match)


def _line_gross(row: dict) -> Fact:
    return _unique_measurement([_gross_reading(e, row.get("line.gross_weight_unit", []))
                                for e in row.get("line.gross_weight", []) if e.value])


def gross_total(source: Source) -> Fact:
    scope = header(source, "transport.containers", "containers")
    units = source.evidence("transport.gross_weight_unit")
    printed = [_gross_reading(row, units) for row in source.evidence("transport.gross_weight_kg") if row.value]

    calculated = _container_total(source, scope, _line_gross)
    if scope.value and len(scope.value) > 1:
        parts = {value.value for row in source.lines.values() if (value := _line_gross(row)).value is not None}
        printed = [item for item in printed if (calculated and item.value == calculated.value) or item.value not in parts
                   or item.evidence[0].review_status in {"EDITED", "CONFIRMED"}]
    chosen = _unique_measurement(printed)
    if calculated and not printed:
        return calculated
    if calculated and chosen.value is not None and abs(chosen.value - calculated.value) > Decimal(1):
        return Fact(None, chosen.evidence + calculated.evidence, True)
    return chosen


def _unique_measurement(values: list[Fact]) -> Fact:
    if not values:
        return Fact(None, ())
    if any(item.ambiguous or item.value != values[0].value for item in values):
        return Fact(None, tuple(e for item in values for e in item.evidence), True)
    return next((item for item in values if item.trusted), values[0])


def package_total(source: Source) -> tuple[Fact, Fact]:
    count, unit = header(source, "transport.packages", "packages"), header(source, "transport.package_unit", "unit")
    if source.doc_type == PACKING and not count.evidence:
        parts = [e for e in source.evidence("packing.total_bundles") if e.value]
        if parts:
            boxes = [fact([e for e in source.evidence("transport.container_no") if e.page == part.page], "containers") for part in parts]
            scope = header(source, "transport.containers", "containers")
            values = [_decimal(e) for e in parts]
            if (all(value is not None and value == value.to_integral_value() and value > 0 for value in values)
                    and all(box.value and len(box.value) == 1 for box in boxes)
                    and len({box.value for box in boxes}) == len(parts)
                    and frozenset().union(*(box.value for box in boxes)) == scope.value):
                return Fact(sum(values), tuple(parts) + tuple(e for box in boxes for e in box.evidence)), Fact("BUNDLES", ())
    return count, unit


def _compare_cargo_total(rule: Rule, left: Source, right: Source, link: Link, group: str) -> Check | None:
    scopes = [header(source, "transport.containers", "containers") for source in (left, right)]
    same_scope = _same(*scopes) or (link.scope == "TRANSPORT" and not all(s.value for s in scopes))
    if rule.kind == "mass":
        a, b = gross_total(left), gross_total(right)
        if not (a.evidence and b.evidence):
            return None
        unit_evidence = ()
        tolerance = Decimal(1)
    else:
        (a, unit_a), (b, unit_b) = package_total(left), package_total(right)
        if not (a.evidence and b.evidence and _same(unit_a, unit_b)):
            return None
        unit_evidence = unit_a.evidence + unit_b.evidence
        tolerance = Decimal(0)
    if not same_scope:
        return _outcome(rule, left, right, Fact(None, ()), Fact(None, ()), group, NOT_APPLICABLE,
                        "Tổng chỉ đối chiếu khi hai nguồn bao phủ cùng phạm vi container.", extra=scopes[0].evidence + scopes[1].evidence)
    if a.value is None or b.value is None:
        return None
    match = abs(a.value - b.value) <= tolerance
    status = MATCH if match else MISMATCH if a.trusted and b.trusted else VERIFY
    result = _outcome(rule, left, right, a, b, group, status, rule.basis, extra=unit_evidence)
    if rule.kind == "mass" and status == VERIFY:
        result.comparison_values = {source.key: f"{value.value:f} kg" for source, value in ((left, a), (right, b))}
    elif rule.kind == "packages":
        result.comparison_values = {source.key: f"{value.value:f} {unit_a.value}" for source, value in ((left, a), (right, b))}
    return result


def _compare_volume(rule: Rule, left: Source, right: Source, link: Link | None, group: str) -> Check | None:
    scope_a, scope_b = (header(source, "transport.containers", "containers") for source in (left, right))
    a, summed_a = _volume_total(left, scope_a)
    b, summed_b = _volume_total(right, scope_b)
    if not a.evidence and not b.evidence:
        return None
    proof = scope_a.evidence + scope_b.evidence
    same_boxes = _same(scope_a, scope_b)
    different_boxes = scope_a.value and scope_b.value and not same_boxes
    if different_boxes or ((summed_a or summed_b) and not same_boxes):
        return _outcome(rule, left, right, a, b, group, NOT_APPLICABLE,
                        "Chỉ đối chiếu tổng thể tích khi xác định cùng danh sách container.", extra=proof)
    if a.ambiguous or b.ambiguous:
        return _outcome(rule, left, right, a, b, group, VERIFY,
                        "Chưa xác định được tổng thể tích. Kiểm tra ô tổng, đơn vị và các dòng container trên bản gốc.")
    if a.value is None or b.value is None:
        status = NOT_APPLICABLE if summed_a or summed_b else MISSING
        return _outcome(rule, left, right, a, b, group, status,
                        "Một chứng từ chưa có tổng thể tích hoặc đủ dữ liệu và đơn vị để tính tổng.")
    if not ((same_boxes and link and link.scope == "CONTAINERS") or _same_scope(left, right, link, rule, None)):
        return _outcome(rule, left, right, a, b, group, VERIFY,
                        "Chưa xác nhận cùng phạm vi để đối chiếu tổng thể tích.", extra=proof, verify_risk="INFO")
    if abs(a.value - b.value) <= VOLUME_TOLERANCE:
        return _outcome(rule, left, right, a, b, group, MATCH,
                        "Tổng thể tích cùng phạm vi khớp sau khi quy về m³, với dung sai 0,01 m³.", extra=proof)
    return _outcome(rule, left, right, a, b, group, MISMATCH if a.trusted and b.trusted else VERIFY,
                    "Tổng thể tích cùng phạm vi chênh quá 0,01 m³. Đối chiếu ô tổng và số liệu từng container.", extra=proof)


def compare(rule: Rule, left: Source, right: Source, link: Link | None, group: str,
            left_row: dict | None = None, right_row: dict | None = None) -> Check | None:
    if rule.field.startswith("insurance.") and not _same(
        header(left, "document.doc_number", "id"), header(right, "document.doc_number", "id")
    ):
        return None
    if rule.kind == "instrument_date" and (
        left.doc_type != right.doc_type or not _same(header(left, "document.doc_number", "id"),
                                                   header(right, "document.doc_number", "id"))
    ):
        return None
    if rule.kind == "volume":
        return _compare_volume(rule, left, right, link, group)
    if left_row is None:
        a = header(left, rule.field, rule.kind)
        b = header(right, rule.field, rule.kind)
    else:
        a = fact(left_row.get(rule.field, []), rule.kind)
        b = fact((right_row or {}).get(rule.field, []), rule.kind)
    if a.ambiguous or b.ambiguous:
        if rule.kind == "payment_method":
            return _outcome(rule, left, right, a, b, group, VERIFY,
                            "Có phương thức chưa nhận diện được hoặc có nhiều phương thức trên một chứng từ.")
        return _outcome(rule, left, right, a, b, group, VERIFY,
                        "Giá trị chưa đọc chắc chắn, định dạng mơ hồ hoặc có nhiều kết quả trích xuất cho cùng trường.")
    if a.value is None or b.value is None:
        if rule.kind == "payment_terms":
            if a.value is None and b.value is None:
                return None
            return _outcome(rule, left, right, a, b, group, NOT_APPLICABLE,
                            "Điều kiện chỉ được nêu trên một chứng từ. Phương thức thanh toán được đối chiếu riêng.")
        expected = (a.value is None and left.doc_type in rule.expected_for or
                    b.value is None and right.doc_type in rule.expected_for)
        if a.value is None and b.value is None and not expected:
            return None
        return _outcome(rule, left, right, a, b, group, MISSING,
                        "Thiếu giá trị có thể đối chiếu trên một hoặc cả hai chứng từ.")
    if rule.kind == "compliance" and left.doc_type != right.doc_type:
        return _outcome(rule, left, right, a, b, group, NOT_APPLICABLE, rule.basis)
    context, evidence = _context(rule, left, right, left_row, right_row)
    if context:
        return _outcome(rule, left, right, a, b, group, VERIFY, context, extra=evidence, verify_risk="INFO")
    if rule.kind == "party_address":
        same_place = a.value.base == b.value.base
        conflict = a.value.postal_code and b.value.postal_code and a.value.postal_code != b.value.postal_code
        if same_place and not conflict:
            return _outcome(rule, left, right, a, b, group, MATCH,
                            "Cùng địa chỉ sau khi chuẩn hóa cách viết. Mã bưu chính có thể được ghi bổ sung.")
        return _outcome(rule, left, right, a, b, group, VERIFY,
                        "Địa chỉ hoặc mã bưu chính khác nhau. Kiểm tra địa chỉ đăng ký và địa chỉ giao dịch trên nguồn.")
    if rule.kind in {"payment_method", "payment_terms"} and not _same(a, b):
        detail = "Hai chứng từ ghi phương thức thanh toán khác nhau." if rule.kind == "payment_method" else "Hai chứng từ ghi điều kiện thanh toán khác nhau."
        result = _outcome(rule, left, right, a, b, group, VERIFY, detail)
        result.action = "Đối chiếu điều khoản thanh toán trên hai bản gốc và phụ lục của giao dịch."
        return result

    original_a, original_b = a, b
    kind = rule.kind
    compatible_scope = _same_scope(left, right, link, rule, left_row)
    if left_row is not None and right_row is not None:
        compatible_scope = compatible_scope and _trusted_line_identity(left_row, right_row)
    tolerance = Decimal(0)
    factors = None
    if kind == "mass":
        prefix = rule.field.removesuffix("_kg")
        a, b = _measure(left, a, f"{prefix}_unit"), _measure(right, b, f"{prefix}_unit")
        if a.value is None or b.value is None:
            return _outcome(rule, left, right, a, b, group, VERIFY if a.ambiguous or b.ambiguous else MISSING,
                            "Thiếu đơn vị khối lượng in trên nguồn hoặc đơn vị chưa xác định.", verify_risk="INFO")
        tolerance = Decimal(1)
    if kind in {"price", "line_quantity", "packages", "goods_quantity", "line_packages"}:
        if kind == "line_packages":
            unit_a = fact((left_row or {}).get("line.package_unit", []), "unit")
            unit_b = fact((right_row or {}).get("line.package_unit", []), "unit")
        else:
            key = "transport.goods_unit" if kind == "goods_quantity" else "transport.package_unit"
            unit_a, unit_b = _unit_at(left, left_row, key), _unit_at(right, right_row, key)
            if kind == "price":
                unit_a, unit_b = _price_unit(left_row, unit_a), _price_unit(right_row, unit_b)
        evidence += unit_a.evidence + unit_b.evidence
        factors = next((scale for scale in (MASS_FACTORS, VOLUME_FACTORS)
                        if unit_a.value in scale and unit_b.value in scale), None)
        if kind in {"line_quantity", "goods_quantity"} and factors:
            a = Fact(a.value * factors[unit_a.value], a.evidence)
            b = Fact(b.value * factors[unit_b.value], b.evidence)
        elif not _same(unit_a, unit_b) and not (kind == "price" and factors):
            status = NOT_APPLICABLE if unit_a.value and unit_b.value else MISSING
            return _outcome(rule, left, right, a, b, group, status,
                            "Chỉ đối chiếu khi có cùng đơn vị hoặc căn cứ quy đổi.", extra=evidence)
    if kind in {"price", "money", "payment_amount", "insured_amount"}:
        currency_field = {"payment_amount": "payment.currency", "insured_amount": "insurance.currency"}.get(kind)
        if currency_field:
            curr_a, curr_b = header(left, currency_field, "currency"), header(right, currency_field, "currency")
        else:
            curr_a, curr_b = _currency(left, left_row), _currency(right, right_row)
        evidence += curr_a.evidence + curr_b.evidence
        if not _same(curr_a, curr_b):
            if not curr_a.value and not curr_b.value and a.value == b.value and kind == "money":
                return _outcome(rule, left, right, a, b, group, MATCH,
                                "Khớp con số đã đọc. Cần đồng tiền ghi trên nguồn để xác nhận trị giá.", extra=evidence)
            return _outcome(rule, left, right, a, b, group,
                            NOT_APPLICABLE if curr_a.value and curr_b.value else MISSING,
                            "Đồng tiền khác nhau hoặc thiếu. Cần cùng đồng tiền để so trị giá.", extra=evidence)
        tolerance = Decimal("0.00001") if kind == "price" else _money_tolerance(curr_a.value)
    if kind == "price":
        base_a = fact((left_row or {}).get("line.price_base_quantity", []), "number")
        base_b = fact((right_row or {}).get("line.price_base_quantity", []), "number")
        evidence += base_a.evidence + base_b.evidence
        if base_a.value is not None and base_b.value is not None and base_a.value > 0 and base_b.value > 0:
            a = Fact(a.value / base_a.value, a.evidence)
            b = Fact(b.value / base_b.value, b.evidence)
        elif base_a.value is not None or base_b.value is not None or base_a.ambiguous or base_b.ambiguous:
            return _outcome(rule, left, right, a, b, group, VERIFY,
                            "Thiếu cơ sở quy đổi đơn giá hoặc cơ sở đơn giá không hợp lệ.", extra=evidence)
        if factors:
            a = replace(a, value=a.value / factors[unit_a.value])
            b = replace(b, value=b.value / factors[unit_b.value])
    if kind in {"line_volume", "line_mass"}:
        unit_key = f"{rule.field}_unit"
        unit_a = fact((left_row or {}).get(unit_key, []), "unit")
        unit_b = fact((right_row or {}).get(unit_key, []), "unit")
        evidence += unit_a.evidence + unit_b.evidence
        factors = MASS_FACTORS if kind == "line_mass" else VOLUME_FACTORS
        if unit_a.value not in factors or unit_b.value not in factors:
            return _outcome(rule, left, right, a, b, group,
                            NOT_APPLICABLE if unit_a.value and unit_b.value else MISSING,
                            "Chưa có đơn vị xác định để quy đổi về cùng đại lượng.", extra=evidence)
        a, b = Fact(a.value * factors[unit_a.value], a.evidence), Fact(b.value * factors[unit_b.value], b.evidence)
        tolerance = Decimal(1) if kind == "line_mass" else Decimal("0.01")

    equal = _same(a, b)
    if isinstance(a.value, Decimal) and isinstance(b.value, Decimal):
        equal = abs(a.value - b.value) <= tolerance
    if kind == "hs" and a.value[:6] == b.value[:6] and not equal:
        return _outcome(rule, left, right, a, b, group, MATCH,
                        "Khớp sáu số HS quốc tế. Phần mở rộng theo biểu thuế cần xem riêng theo nước khai báo.")
    if kind == "party" and not equal:
        tax_a, tax_b = (header(source, rule.field + ".tax_code", "id") for source in (left, right))
        country_a, country_b = (header(source, rule.field + ".country_code", "origin") for source in (left, right))
        if _same(tax_a, tax_b) and _same(country_a, country_b) and all(
            item.trusted for item in (tax_a, tax_b, country_a, country_b)
        ):
            return _outcome(rule, left, right, a, b, group, MATCH,
                            "Cách viết tên khác nhau. Mã định danh thuế và quốc gia của cùng vai trò trùng khớp.",
                            extra=tax_a.evidence + tax_b.evidence + country_a.evidence + country_b.evidence)
    if kind == "containers" and isinstance(a.value, frozenset) and isinstance(b.value, frozenset):
        if (a.value < b.value or b.value < a.value) and a.value & b.value:
            packing = next((source for source in (left, right) if source.doc_type == PACKING), None)
            if packing and packing.evidence("packing.bundle_order_no") and {left.doc_type, right.doc_type} == {INVOICE, PACKING}:
                return _outcome(rule, left, right, a, b, group, NOT_APPLICABLE,
                                "Bảng kê từng đơn hàng dùng một phần container đã liệt kê trên hóa đơn.")
            return _outcome(rule, left, right, a, b, group, VERIFY,
                            "Có container trùng và một danh sách là tập con. Có thể là chứng từ theo từng phần lô.",
                            verify_risk="INFO")
        if (a.value.isdisjoint(b.value) and left.doc_type == right.doc_type == PACKING
                and left.same_lot_confirmed and right.same_lot_confirmed and left.document_id == right.document_id
                and left.evidence("packing.bundle_order_no") and right.evidence("packing.bundle_order_no")):
            return _outcome(rule, left, right, a, b, group, NOT_APPLICABLE,
                            "Hai bảng kê ghi container riêng cho từng phần của lô đã xác nhận.")
    if kind == "waybill" and a.value & b.value and not equal:
        return _outcome(rule, left, right, a, b, group, VERIFY,
                        "Có vận đơn chung và có số bổ sung. Kiểm tra phạm vi MBL, HBL hoặc vận đơn tách.",
                        verify_risk="INFO")
    if rule.field == "transport.voyage" and not equal and _same(
        header(left, "transport.vessel"), header(right, "transport.vessel")
    ):
        return _outcome(rule, left, right, a, b, group, VERIFY,
                        "Cùng tên tàu nhưng mã chuyến khác. Kiểm tra booking, chiều chuyến, cảng và lịch sửa đổi.",
                        verify_risk="INFO")
    if equal and (compatible_scope or kind not in {"mass", "packages", "money", "line_quantity", "number",
                                                   "goods_quantity", "line_packages", "line_volume", "line_mass"}):
        return _outcome(rule, left, right, a, b, group, MATCH, rule.basis, extra=evidence)
    if equal:
        return _outcome(rule, left, right, a, b, group, VERIFY,
                        "Giá trị bằng nhau nhưng chưa xác nhận cùng phạm vi chứng từ.", extra=evidence, verify_risk="INFO")
    verify_risk = "WARNING"
    if not original_a.trusted or not original_b.trusted or any(not e.trusted for e in evidence if e.value):
        reason = "Có khác biệt trong kết quả đọc; ít nhất một giá trị OCR hoặc dữ liệu trích xuất chưa được xác thực."
    elif not compatible_scope:
        reason = "Chứng từ có liên kết nhưng chưa xác định cùng phạm vi lô, chặng hoặc dòng hàng."
        verify_risk = "INFO"
    elif kind in {"waybill", "containers", "seal", "route", "scheduled", "instrument_date", "party", "party_attribute",
                  "description", "unit", "price_basis", "named_place", "commercial", "compliance",
                  "payment_amount", "insured_amount", "settlement_currency"}:
        reason = rule.basis
        if kind in {"waybill", "containers", "seal", "scheduled", "unit", "price_basis"}:
            verify_risk = "INFO"
    elif kind == "origin" and (len(a.value) != 2 or len(b.value) != 2):
        reason = "Chưa quy được cả hai cách ghi về mã nước xuất xứ có thể đối chiếu."
    else:
        return _outcome(rule, left, right, a, b, group, MISMATCH,
                        "Giá trị trên hai nguồn đã xác thực khác nhau trong cùng phạm vi. " + rule.basis, extra=evidence)
    return _outcome(rule, left, right, a, b, group, VERIFY, reason, extra=evidence, verify_risk=verify_risk)


def _line_key(row: dict, key: str, canonical) -> str | None:
    values = {canonical(e.value) for e in row.get(key, ()) if e.value}
    return next(iter(values)) if len(values) == 1 and all(values) else None


def match_lines(left: Source, right: Source, *, focused: bool = False) -> tuple[list[tuple[dict, dict]], bool]:
    """Only unique identities may pair. Identical sequence numbers prove nothing."""
    unmatched_left, unmatched_right = dict(left.lines), dict(right.lines)
    pairs = []
    keys = (("line.order_no", identifier), ("line.sku", identifier), ("line.spec", words), ("line.description", _description))
    for key, normalizer in keys:
        a: dict[str, list[int]] = defaultdict(list)
        b: dict[str, list[int]] = defaultdict(list)
        for index, row in unmatched_left.items():
            if token := _line_key(row, key, normalizer):
                a[token].append(index)
        for index, row in unmatched_right.items():
            if token := _line_key(row, key, normalizer):
                b[token].append(index)
        for token in sorted(a.keys() & b.keys()):
            if len(a[token]) != 1 or len(b[token]) != 1:
                continue
            if key == "line.description" and len(token.split()) < 2:
                continue
            i, j = a[token][0], b[token][0]
            first, second = unmatched_left[i], unmatched_right[j]
            if key != "line.sku" and not (focused and key == "line.order_no" and _trusted_reference(first, second, key)):
                sku_a = _line_key(first, "line.sku", identifier)
                sku_b = _line_key(second, "line.sku", identifier)
                if sku_a and sku_b and sku_a != sku_b:
                    continue
            pairs.append((unmatched_left.pop(i), unmatched_right.pop(j)))
    return pairs, bool(unmatched_left or unmatched_right)


def _trusted_reference(a: dict, b: dict, key: str) -> bool:
    left, right = (fact(row.get(key, []), "id") for row in (a, b))
    return _same(left, right) and left.trusted and right.trusted and len(left.value) == 1


def _trusted_line_identity(a: dict, b: dict) -> bool:
    for key, canonical in (("line.order_no", identifier), ("line.sku", identifier),
                           ("line.spec", words), ("line.description", _description)):
        left = _line_key(a, key, canonical)
        right = _line_key(b, key, canonical)
        if left and left == right and all(
            any(e.value and canonical(e.value) == left and e.trusted for e in row.get(key, ())) for row in (a, b)
        ):
            return True
    return False


def _internal(source: Source, group: str, rule: str, title: str, facts: tuple[Fact, ...],
              result: bool | None, reason: str, *, calculated: Decimal | None = None,
              missing: bool = False, ambiguous_only: bool = False) -> Check:
    if result is True:
        status, severity = MATCH, "INFO"
    elif result is None and missing and not any(f.ambiguous for f in facts):
        status, severity = MISSING, "INFO"
    elif result is False and not ambiguous_only and all(f.trusted for f in facts if f.value is not None):
        status, severity = MISMATCH, "ERROR"
    else:
        status, severity = VERIFY, "WARNING"
        if result is False and any(not f.trusted for f in facts if f.value is not None):
            reason += " Có nguồn OCR hoặc dữ liệu trích xuất chưa xác thực."
    return Check(rule, title, status, severity, reason,
                 "" if status == MATCH else "Mở nguồn và đối chiếu từng thành phần trước khi xác nhận.", group,
                 (source,), tuple(e for f in facts for e in f.evidence), format(calculated, "f") if calculated is not None else None)


def _has_value(value: Fact) -> bool:
    return value.value is not None or value.ambiguous


def _invoice_line(source: Source, group: str, row: dict) -> Check | None:
    qty, price, amount, base, allowance, charge = (
        fact(row.get(f"line.{key}", []), "number")
        for key in ("quantity", "unit_price", "amount", "price_base_quantity", "allowance_amount", "charge_amount")
    )
    if not _has_value(price) and not _has_value(amount):
        return None
    currency = _currency(source, row)
    facts = (qty, price, amount, base, allowance, charge, currency)
    expected = None
    if not any(f.ambiguous for f in facts) and all(f.value is not None for f in (qty, price, amount, currency)):
        divisor = base.value if base.value is not None else Decimal(1)
        if divisor > 0:
            expected = qty.value * price.value / divisor - (allowance.value or 0) + (charge.value or 0)
    reason = ("Số lượng × đơn giá ÷ cơ sở giá − giảm trừ + phụ phí cấp dòng."
              if expected is not None else "Cần đủ số lượng, đơn giá, thành tiền, đồng tiền và cơ sở tính giá hợp lệ.")
    # An unlisted adjustment is not assumed to be zero for declaring a mismatch.
    missing_adjustment = allowance.value is None or charge.value is None
    return _internal(source, group, "invoice_line", "Tính thành tiền dòng hàng", facts,
                     abs(expected - amount.value) <= _money_tolerance(currency.value) if expected is not None else None,
                     reason, calculated=expected, missing=any(f.value is None for f in (qty, price, amount, currency)),
                     ambiguous_only=missing_adjustment)


def _totals(source: Source, group: str) -> list[Check]:
    line_net, exclusive, inclusive, tax, allowance, charge = (
        header(source, f"totals.{key}", "number") for key in (
            "line_net_total", "tax_exclusive_amount", "tax_inclusive_amount", "tax_amount", "allowance_amount", "charge_amount",
        )
    )
    currency = _currency(source, None)
    tolerance = _money_tolerance(currency.value)
    checks = []
    document_total = header(source, "totals.total_amount", "number")
    subtotal_target = line_net if _has_value(line_net) else document_total
    if _has_value(subtotal_target) and source.lines:
        amounts = [fact(row.get("line.amount", []), "number") for row in source.lines.values()]
        currencies = [_currency(source, row) for row in source.lines.values()]
        complete = (subtotal_target.value is not None and currency.value is not None
                    and all(a.value is not None for a in amounts) and all(_same(c, currency) for c in currencies))
        calculated = sum((a.value for a in amounts), Decimal(0)) if complete else None
        # Extracted line coverage is not independently guaranteed on scans or
        # truncated source regions, so a subtotal difference needs a human check.
        checks.append(_internal(
            source, group, "invoice_subtotal", "Tổng thành tiền các dòng hàng", (subtotal_target, *amounts, *currencies, currency),
            abs(calculated - subtotal_target.value) <= tolerance if complete else None,
            "Cộng các dòng cùng tiền tệ và đối chiếu với tổng dòng ghi riêng trên hóa đơn." if _has_value(line_net)
            else "So tổng số tiền đọc được ở các dòng với tổng ghi trên hóa đơn; kiểm tra thuế, phụ phí hoặc giảm trừ nếu chênh.",
            calculated=calculated, missing=not complete, ambiguous_only=True,
        ))
    for key, title, target, operands, signs in (
        ("invoice_exclusive", "Tổng trước thuế", exclusive, (line_net, allowance, charge), (1, -1, 1)),
        ("invoice_inclusive", "Tổng gồm thuế", inclusive, (exclusive, tax), (1, 1)),
    ):
        if not _has_value(target):
            continue
        complete = currency.value is not None and all(f.value is not None for f in (target, *operands))
        calculated = sum((f.value * sign for f, sign in zip(operands, signs)), Decimal(0)) if complete else None
        checks.append(_internal(
            source, group, key, title, (target, *operands, currency),
            abs(calculated - target.value) <= tolerance if complete else None,
            "Đối chiếu tổng với các thành phần ghi riêng trên hóa đơn và dung sai làm tròn theo tiền tệ.",
            calculated=calculated, missing=not complete,
        ))
    return checks


def _cargo_totals(source: Source, group: str) -> list[Check]:
    checks = []
    for rule, title, key, unit, line_key, line_unit, conversion, tolerance in (
        ("goods.quantity_total", "Tổng lượng hàng theo dòng", "transport.goods_quantity", "transport.goods_unit",
         "line.quantity", "line.unit", None, Decimal(0)),
        ("goods.package_total", "Tổng kiện theo dòng", "transport.packages", "transport.package_unit",
         "line.package_count", "line.package_unit", None, Decimal(0)),
        ("goods.gross_total", "Tổng gross theo dòng", "transport.gross_weight_kg", "transport.gross_weight_unit",
         "line.gross_weight", "line.gross_weight_unit", MASS_FACTORS, Decimal(1)),
        ("goods.net_total", "Tổng net theo dòng", "transport.net_weight_kg", "transport.net_weight_unit",
         "line.net_weight", "line.net_weight_unit", MASS_FACTORS, Decimal(1)),
        ("goods.volume_total", "Tổng thể tích theo dòng", "transport.volume_cbm", "transport.volume_unit",
         "line.volume", "line.volume_unit", VOLUME_FACTORS, Decimal("0.01")),
    ):
        total = header(source, key, "number")
        if not _has_value(total):
            continue
        values = [fact(row.get(line_key, []), "number") for row in source.lines.values()]
        if not any(_has_value(value) for value in values):
            continue
        units = [header(source, unit, "unit"), *(fact(row.get(line_unit, []), "unit") for row in source.lines.values())]
        facts = (total, *values, *units)
        complete = all(f.value is not None for f in facts)
        same_unit = all(_same(units[0], other) for other in units[1:])
        factors = conversion
        if rule == "goods.quantity_total" and not same_unit:
            factors = next((basis for basis in (MASS_FACTORS, VOLUME_FACTORS) if all(u.value in basis for u in units)), None)
        if complete and not same_unit and (not factors or any(u.value not in factors for u in units)):
            checks.append(Check(rule, title, NOT_APPLICABLE, "INFO", "Các dòng dùng đơn vị hoặc cấp đóng gói khác nhau.",
                                "Chỉ cộng các dòng có căn cứ quy đổi.", group, (source,),
                                tuple(e for value in facts for e in value.evidence)))
            continue
        calculated = None
        target = total.value
        if complete:
            if not same_unit and factors:
                target *= factors[units[0].value]
                calculated = sum((value.value * factors[u.value] for value, u in zip(values, units[1:])), Decimal(0))
            else:
                calculated = sum((value.value for value in values), Decimal(0))
        checks.append(_internal(source, group, rule, title, facts,
                                abs(calculated - target) <= tolerance if calculated is not None else None,
                                "So tổng ghi riêng với tổng các dòng đã đọc. Kiểm tra dòng thiếu hoặc tổng phụ nếu lệch.",
                                calculated=calculated, missing=not complete, ambiguous_only=True))
    return checks


def internal_checks(source: Source, group: str) -> list[Check]:
    checks = []
    gross = header(source, "transport.gross_weight_kg", "number")
    net = header(source, "transport.net_weight_kg", "number")
    if _has_value(gross) and _has_value(net):
        gross_kg = _measure(source, gross, "transport.gross_weight_unit") if gross.value is not None else gross
        net_kg = _measure(source, net, "transport.net_weight_unit") if net.value is not None else net
        complete = gross_kg.value is not None and net_kg.value is not None
        checks.append(_internal(
            source, group, "gross_net", "Đối chiếu gross và net", (gross_kg, net_kg),
            gross_kg.value >= net_kg.value >= 0 if complete else None,
            "Khối lượng gross của hàng phải lớn hơn hoặc bằng net khi dùng cùng phạm vi và đơn vị.",
            missing=not complete,
        ))
    count = header(source, "transport.container_count", "number")
    ids = header(source, "transport.containers", "containers")
    if _has_value(count) and _has_value(ids):
        unique = Decimal(len(ids.value)) if ids.value is not None else None
        valid = count.value == unique if count.value is not None and unique is not None else None
        checks.append(_internal(
            source, group, "container_count", "Đối chiếu số lượng container", (count, ids), valid,
            "So số khai báo với số mã container đọc được. Chênh lệch có thể do danh sách nhiều trang hoặc OCR bỏ sót.",
            calculated=unique, ambiguous_only=unique is None or count.value is None or unique < count.value,
        ))
    on_board = header(source, "transport.on_board_date", "date")
    actual = header(source, "transport.actual_arrival_date", "date")
    if _has_value(on_board) and _has_value(actual):
        complete = on_board.value is not None and actual.value is not None
        checks.append(_internal(
            source, group, "transport_dates", "Trình tự ngày vận chuyển", (on_board, actual),
            on_board.value <= actual.value if complete else None,
            "Ngày đến thực tế phải bằng hoặc sau ngày on-board trong cùng chặng.",
        ))
    if source.doc_type == INVOICE:
        checks.extend(check for row in source.lines.values() if (check := _invoice_line(source, group, row)))
        checks.extend(_totals(source, group))
    if source.doc_type in GOODS and source.lines:
        checks.extend(_cargo_totals(source, group))
    return checks


def _line_evidence(source: Source) -> tuple[Evidence, ...]:
    return tuple(
        e for row in source.lines.values() for key in ("line.sku", "line.description", "line.spec")
        for e in row.get(key, ()) if e.value
    )


def _link_evidence(source: Source) -> tuple[Evidence, ...]:
    values = {}
    for key in (*BILL_KEYS, "invoice.identity", "contract.identity", "packing.identity", "packing.bundle_order_no",
                "party.buyer", "party.importer", "party.seller", "party.exporter", "transport.containers",
                "party.shipper", "party.consignee", "transport.loading_port", "transport.discharge_port"):
        for evidence in source.evidence(key):
            if evidence.value:
                values.setdefault((key, evidence.page, evidence.value), evidence)
    return tuple(values.values())


def _bundle_totals(source: Source, group: str) -> list[Check]:
    checks = []
    for total in source.evidence("packing.total_bundles"):
        rows = [row for row in source.lines.values() if any(e.page == total.page for e in row.get("line.bundle_no", []))]
        for detail_key, total_key, title in (
            ("line.bundle_no", "packing.total_bundles", "Số bó trong bảng kê"),
            ("line.bundle_pieces", "packing.total_pieces", "Tổng số thanh theo từng bó"),
            ("line.bundle_mbf", "packing.total_mbf", "Tổng MBF theo từng bó"),
        ):
            values = [fact(row.get(detail_key, []), "text" if detail_key == "line.bundle_no" else "number") for row in rows]
            declared = fact([e for e in source.evidence(total_key) if e.page == total.page], "number")
            if declared.value is None or not values:
                continue
            complete = all(field.value is not None for field in values)
            calculated = None
            if complete:
                calculated = Decimal(len(values)) if detail_key == "line.bundle_no" else sum((v.value for v in values), Decimal(0))
            checks.append(_internal(
                source, group, f"bundle.sum.{total_key}", title, (declared, *values),
                declared.value == calculated if calculated is not None else None,
                "Kiểm tra dòng tổng in trên cùng bảng kê theo đúng cột và đơn vị.",
                calculated=calculated, ambiguous_only=True,
            ))
    return checks


def _bundle_invoice_mbf(invoice: Source, packing: Source, group: str) -> list[Check]:
    checks = []
    for order in packing.evidence("packing.bundle_order_no"):
        if not order.value:
            continue
        target = identifier(order.value)
        rows = [row for row in invoice.lines.values() if _line_key(row, "line.order_no", identifier) == target]
        if len(rows) != 1:
            continue
        row = rows[0]
        unit = fact(row.get("line.unit", []), "unit")
        if unit.value != "MBF":
            continue
        ordered = fact(row.get("line.quantity", []), "number")
        packed = fact([e for e in packing.evidence("packing.total_mbf") if e.page == order.page], "number")
        if ordered.value is None or packed.value is None:
            continue
        order_evidence = fact(row.get("line.order_no", []), "id")
        trusted = all(f.trusted for f in (ordered, packed, unit, order_evidence)) and order.trusted
        matches = ordered.value == packed.value
        checks.append(_outcome(
            BUNDLE_MBF_RULE, invoice, packing, ordered, packed, group,
            MATCH if matches else MISMATCH if trusted else VERIFY,
            "So lượng MBF trên Invoice với dòng tổng MBF của bảng kê cùng số đơn hàng.",
            extra=order_evidence.evidence + unit.evidence + (order,), verify_risk="INFO",
        ))
    return checks


def _partition_checks(members: list[Source], group: str) -> list[Check]:
    checks = []
    for anchor in (source for source in members if source.doc_type == INVOICE):
        total_containers = header(anchor, "transport.containers", "containers")
        invoice = header(anchor, "invoice.identity", "id")
        if not isinstance(total_containers.value, frozenset) or len(total_containers.value) < 2 or not invoice.value:
            continue
        for doc_type in (PACKING, BILL):
            parts = []
            for source in members:
                if source.doc_type != doc_type or not _same(invoice, header(source, "invoice.identity", "id")):
                    continue
                boxes = header(source, "transport.containers", "containers")
                if isinstance(boxes.value, frozenset) and boxes.value < total_containers.value:
                    parts.append((source, boxes))
            represented = set().union(*(boxes.value for _, boxes in parts))
            if represented != total_containers.value or sum(len(boxes.value) for _, boxes in parts) != len(represented):
                continue
            sources = (anchor, *(source for source, _ in parts))
            coverage = (invoice, total_containers, *(boxes for _, boxes in parts))
            for category, title, key, kind, tolerance in (
                ("partition.packages", "Tổng số kiện theo các phần của lô", "transport.packages", "packages", Decimal(0)),
                ("partition.gross_weight", "Tổng gross theo các phần của lô", "transport.gross_weight_kg", "mass", Decimal(1)),
            ):
                facts = tuple(header(source, key, "number") for source in sources)
                if any(f.value is None for f in facts):
                    continue
                if kind == "mass":
                    facts = tuple(_measure(source, value, "transport.gross_weight_unit")
                                  for source, value in zip(sources, facts))
                    units: tuple[Fact, ...] = ()
                else:
                    units = tuple(header(source, "transport.package_unit", "unit") for source in sources)
                    if not all(_same(units[0], unit) for unit in units):
                        continue
                if any(f.value is None for f in facts):
                    continue
                sum_parts = sum((f.value for f in facts[1:]), Decimal(0))
                matches = abs(sum_parts - facts[0].value) <= tolerance
                result = _internal(
                    anchor, group, category, title, (*facts, *units, *coverage), matches,
                    "Tổng các phần có container rời nhau và phủ đủ danh sách ghi trên hóa đơn.",
                    calculated=sum_parts,
                )
                result.sources = sources
                checks.append(result)
    return checks


def _cross_transport_dates(left: Source, right: Source, link: Link | None, group: str) -> list[Check]:
    if not link or link.scope != "TRANSPORT" or not {left.doc_type, right.doc_type} <= TRANSPORT:
        return []
    for key, kind in (("transport.vessel", "text"), ("transport.voyage", "text"), ("transport.containers", "containers")):
        a, b = header(left, key, kind), header(right, key, kind)
        if a.value is not None and b.value is not None and a.value != b.value:
            return []
    checks = []
    for departure, arrival in ((left, right), (right, left)):
        loaded = header(departure, "transport.on_board_date", "date")
        actual = header(arrival, "transport.actual_arrival_date", "date")
        if loaded.value is None or actual.value is None:
            continue
        result = _internal(
            departure, group, "transport_dates", "Trình tự ngày vận chuyển", (loaded, actual),
            loaded.value <= actual.value, "So ngày on-board với ngày đến thực tế trên hai chứng từ cùng chặng.",
        )
        result.sources = (departure, arrival)
        checks.append(result)
    return checks


def _volume_link(left: Source, right: Source, members: list[Source], pair_links: dict[frozenset[str], Link]) -> Link | None:
    packing, transport = (left, right) if left.doc_type == PACKING else (right, left)
    if packing.doc_type != PACKING or transport.doc_type not in TRANSPORT:
        return None
    scope = header(packing, "transport.containers", "containers")
    for bill in members:
        if bill.doc_type != BILL or not _same(scope, header(bill, "transport.containers", "containers")):
            continue
        packing_link = pair_links.get(frozenset((packing.key, bill.key)))
        transport_link = pair_links.get(frozenset((bill.key, transport.key)))
        if packing_link and packing_link.scope == "CONTAINERS" and transport_link and transport_link.scope == "TRANSPORT":
            return Link(left.key, right.key, packing_link.strength, (), "CONTAINERS")
    return None


def _container_rows(source: Source) -> dict[str, list[tuple[Fact, dict]]]:
    boxes = defaultdict(list)
    for row in source.lines.values():
        container = fact(row.get("line.container_no", []), "containers")
        if container.value and len(container.value) == 1:
            boxes[next(iter(container.value))].append((container, row))
    return boxes


def _container_value(source: Source, box: str, rows: list[tuple[Fact, dict]], rule: Rule) -> Fact:
    if rule.kind == "seal":
        seals = [e for _, row in rows for e in row.get(rule.field, []) if e.value]
        scope = header(source, "transport.containers", "containers")
        if scope.value == {box}:
            seals += [e for e in source.evidence("transport.seal_no") if e.value]
        result = fact(seals, "seal")
        return replace(result, evidence=result.evidence + tuple(e for container, _ in rows for e in container.evidence)) if seals else result

    parts = []
    for container, row in rows:
        fields = [e for e in row.get(rule.field, []) if e.value]
        if not fields:
            continue
        if rule.kind == "line_mass":
            value = _line_gross(row)
        elif rule.kind == "line_volume":
            value = _volumes(fields, row.get("line.volume_unit", []))
        else:
            count = fact(fields, "number")
            unit = fact(row.get("line.package_unit", []), "unit")
            value = Fact((count.value, unit.value) if count.value is not None and unit.value else None,
                         count.evidence + unit.evidence, count.ambiguous or unit.ambiguous)
        parts.append(replace(value, evidence=value.evidence + container.evidence))
    if len(parts) > 1 and len({part.evidence[0].page for part in parts if part.evidence[0].page is not None}) != len(parts):
        return Fact(None, tuple(e for part in parts for e in part.evidence), True)
    return _unique_measurement(parts)


def _compare_container_lines(left: Source, right: Source, rules: list[Rule], group: str,
                             compared_totals: dict[str, Check], *, include_missing_seals: bool = False) -> list[Check]:
    left_scope, right_scope = (header(source, "transport.containers", "containers") for source in (left, right))
    shared = (left_scope.value or frozenset()) & (right_scope.value or frozenset())
    single_box = len(shared) == 1 and left_scope.value == right_scope.value
    total_for = {"line.package_count": "transport.packages", "line.gross_weight": "transport.gross_weight_kg",
                 "line.volume": "transport.volume_cbm"}
    rows_a, rows_b = _container_rows(left), _container_rows(right)
    checks = []
    for box in sorted(shared):
        for rule in rules:
            a, b = (_container_value(source, box, rows.get(box, []), rule)
                    for source, rows in ((left, rows_a), (right, rows_b)))
            if not (a.evidence and b.evidence):
                if not include_missing_seals or rule.kind != "seal":
                    continue
                result = _outcome(rule, left, right, a, b, group, MISSING,
                                  "Thiếu số seal có thể gắn với container này trên một hoặc cả hai chứng từ.")
            elif a.value is None or b.value is None:
                result = _outcome(rule, left, right, a, b, group, VERIFY,
                                  "Có dữ liệu theo container nhưng đơn vị hoặc số đo trên nguồn chưa xác định duy nhất.", verify_risk="INFO")
            else:
                equal = _same(a, b)
                if rule.kind in {"line_mass", "line_volume"}:
                    tolerance = Decimal(1) if rule.kind == "line_mass" else VOLUME_TOLERANCE
                    equal = abs(a.value - b.value) <= tolerance
                same_package = rule.kind != "line_packages" or a.value[1] == b.value[1]
                status = (NOT_APPLICABLE if not same_package else MATCH if equal else
                          MISMATCH if a.trusted and b.trusted and rule.kind != "seal" else VERIFY)
                reason = ("Hai nguồn sử dụng cấp đóng gói khác nhau trên cùng container." if not same_package else
                          "Seal khác nhau trên cùng container. Kiểm tra ghi nhận đổi seal." if rule.kind == "seal" and not equal else
                          "So giá trị ghi riêng cho cùng số container.")
                result = _outcome(rule, left, right, a, b, group, status, reason)
                if rule.kind == "line_packages":
                    result.comparison_values = {s.key: f"{v.value[0]:f} {v.value[1]}" for s, v in ((left, a), (right, b))}
                elif rule.kind in {"line_mass", "line_volume"}:
                    unit = "kg" if rule.kind == "line_mass" else "m³"
                    result.comparison_values = {s.key: f"{v.value:f} {unit}" for s, v in ((left, a), (right, b))}
            result.subject = f"Container {box}"
            total = compared_totals.get(total_for.get(rule.field, ""))
            if not (single_box and total and result.status == total.status and result.comparison_values == total.comparison_values):
                checks.append(result)
    return checks


def _compare_invoice_packing_seals(left: Source, right: Source, group: str) -> list[Check]:
    rule = next(rule for rule in LINE_RULES if rule.field == "line.seal_no")
    a, b = (tuple(e for e in _source_evidence(source) if e.key in {rule.field, "transport.seal_no"} and e.value)
            for source in (left, right))
    if a or b:
        per_box = _compare_container_lines(left, right, [rule], group, {}, include_missing_seals=True)
        if any(check.evidence for check in per_box):
            return per_box
        result = _outcome(rule, left, right, Fact(None, a), Fact(None, b), group, VERIFY,
                          "Đã có số seal nhưng chưa xác định được seal thuộc cùng số container trên hai chứng từ.", verify_risk="INFO")
    else:
        result = _outcome(rule, left, right, Fact(None, ()), Fact(None, ()), group, MISSING,
                          "Chưa có số seal ghi trên Invoice và Packing List để đối chiếu.")
    result.action = "Kiểm tra số seal theo từng container trên B/L, giấy báo hàng đến hoặc lệnh giao hàng."
    return [result]


def _compare_ocean_route(rule: Rule, left: Source, right: Source, link: Link, group: str) -> Check | None:
    route_kinds = {"transport.vessel": "vessel", "transport.voyage": "voyage",
                   "transport.loading_port": "port", "transport.discharge_port": "port"}
    a, b = (header(source, rule.field, route_kinds[rule.field]) for source in (left, right))
    if not all(any(e.value for e in item.evidence) for item in (a, b)):
        if {left.doc_type, right.doc_type} == {INVOICE, PACKING}:
            related = []
            if rule.field == "transport.discharge_port":
                for source, value in ((left, a), (right, b)):
                    if any(e.value for e in value.evidence):
                        continue
                    for key in ("transport.destination_port", "transport.delivery_place", "transport.route_to"):
                        if evidence := [item for item in source.evidence(key) if item.value]:
                            related.extend(evidence)
                            break
            result = _outcome(rule, left, right, a, b, group, MISSING,
                              f"Thiếu giá trị ghi rõ cho {rule.label.lower()} trên một hoặc cả hai chứng từ.", extra=tuple(related))
            if related:
                result.reason += " Cảng đích và nơi giao hàng có vai trò riêng."
                result.action = "Đọc nhãn Port of Discharge trên B/L hoặc giấy báo hàng đến để xác nhận cảng dỡ."
            return result
        if (rule.field == "transport.discharge_port" and link.scope == "TRANSPORT"
                and {left.doc_type, right.doc_type} == {BILL, NOTICE}):
            result = _outcome(rule, left, right, a, b, group, MISSING,
                              "Chưa có dữ liệu trích xuất cảng dỡ trên một hoặc cả hai chứng từ đã liên kết.")
            result.action = "Mở đúng trang của vận đơn và giấy báo hàng đến, kiểm tra mục Port of Discharge và bổ sung giá trị đọc được."
            return result
        return None
    if a.ambiguous or b.ambiguous:
        return _outcome(rule, left, right, a, b, group, VERIFY, "Một chứng từ có nhiều giá trị cho cùng trường vận tải; cần xác định chặng tương ứng.")
    if _same(a, b):
        return _outcome(rule, left, right, a, b, group, MATCH, rule.basis)
    if route_kinds[rule.field] == "port":
        for detailed, bare in ((a, b), (b, a)):
            qualified = re.fullmatch(r"(.+?),\s*[A-Za-z]{2,3}", detailed.evidence[0].value or "")
            if qualified and bare.value == _normalized_port(qualified[1]):
                result = _outcome(rule, left, right, a, b, group, MATCH,
                                  "Tên cảng khớp; một chứng từ có ghi thêm mã địa danh sau dấu phẩy.")
                result.comparison_values = {left.key: bare.value, right.key: bare.value}
                return result
    voyages = [header(source, "transport.voyage", "voyage") for source in (left, right)]
    loading = [header(source, "transport.loading_port", "port") for source in (left, right)]
    evidence = tuple(e for item in voyages + loading for e in item.evidence)
    distinct_leg = (all(item.value and item.trusted for item in voyages + loading)
                    and all(port_code(item.value) for item in loading)
                    and not _same(*voyages) and not _same(*loading))
    if distinct_leg:
        return _outcome(rule, left, right, a, b, group, NOT_APPLICABLE,
                        "Cảng xếp và số chuyến khác nhau có căn cứ trên nguồn. Các giá trị có thể thuộc hai chặng vận tải.", extra=evidence)
    result = _outcome(rule, left, right, a, b, group, VERIFY,
                      "Cần xác nhận hai nguồn đang ghi cùng chặng. Một vận đơn có thể đi qua nhiều chặng hoặc được cập nhật sau khi phát hành.",
                      extra=evidence, verify_risk="WARNING" if a.trusted and b.trusted else "INFO")
    result.action = "Đối chiếu vận đơn, booking và thông báo cập nhật của hãng tàu để lấy giá trị cho chặng dỡ hàng dùng để khai."
    return result


def _focused_pair(left: Source, right: Source, link: Link | None, group: str) -> list[Check]:
    pair = frozenset({left.doc_type, right.doc_type})
    policy = FOCUSED_PAIRS.get(pair)
    if not policy or not link or left.status != "EXTRACTED" or right.status != "EXTRACTED":
        return []
    if pair & CUSTOMS and link.scope != ("INVOICE" if INVOICE in pair else "TRANSPORT"):
        return []
    headers, lines = policy
    results = []
    invoice_packing = pair == {INVOICE, PACKING}
    source_ids = [{e.id for e in _source_evidence(source)} for source in (left, right)]
    for rule in HEADER_RULES:
        if rule.field not in headers:
            continue
        if rule.field == "totals.currency" and all(header(s, "payment.currency", "currency").value for s in (left, right)):
            continue
        if rule.field in {"transport.vessel", "transport.voyage", "transport.loading_port", "transport.discharge_port"}:
            check = _compare_ocean_route(rule, left, right, link, group)
        elif rule.kind in {"mass", "packages"}:
            check = _compare_cargo_total(rule, left, right, link, group)
        elif rule.kind == "money" and pair == {CONTRACT, INVOICE}:
            a, b = (header(s, rule.field, "money") for s in (left, right))
            units = [_currency(s, None) for s in (left, right)]
            if a.value is None or b.value is None or not _same(*units):
                continue
            equal = abs(a.value - b.value) <= _money_tolerance(units[0].value)
            check = _outcome(rule, left, right, a, b, group, MATCH if equal else VERIFY,
                             "So tổng trị giá ghi trên hai chứng từ cùng đồng tiền. Xác nhận phạm vi giao hàng nếu chênh lệch.",
                             extra=units[0].evidence + units[1].evidence, verify_risk="INFO")
        else:
            check = compare(rule, left, right, link, group)
        if check is None and invoice_packing and rule.field == "transport.containers":
            check = _outcome(rule, left, right, Fact(None, ()), Fact(None, ()), group, MISSING,
                             "Chưa có số container ghi trên hai chứng từ để đối chiếu.")
        if not check:
            continue
        observed = [any(e.value and e.id in ids for e in check.evidence) for ids in source_ids]
        if check.status == MISSING:
            if rule.field == "transport.discharge_port" or (invoice_packing and rule.field in {"transport.loading_port", "transport.containers"}):
                results.append(check)
                continue
            if pair != {BILL, NOTICE} or rule.field not in {"transport.waybill_no", "transport.containers"} or not any(observed):
                continue
            check.reason = "Hai chứng từ đã liên kết nhưng còn thiếu giá trị cần thiết trên một nguồn để kiểm tra chéo."
        elif not all(observed):
            continue
        results.append(check)

    if pair in ({PACKING, BILL}, {BILL, NOTICE}):
        totals = {check.rule: check for check in results if check.status in {MATCH, MISMATCH}}
        return results + _compare_container_lines(left, right, [rule for rule in LINE_RULES if rule.field in lines], group, totals)
    if invoice_packing:
        results += _compare_invoice_packing_seals(left, right, group)
        lines = lines - {"line.seal_no"}
        if any(s.evidence("packing.bundle_order_no") for s in (left, right)):
            invoice, packing = (left, right) if left.doc_type == INVOICE else (right, left)
            return results + [check for check in _bundle_invoice_mbf(invoice, packing, group) if check.status != MISSING]
    if not lines:
        return results
    pairs, unpaired = match_lines(left, right, focused=True)
    for a, b in pairs:
        order_match = _trusted_reference(a, b, "line.order_no")
        scope = replace(link, scope="PRODUCT") if order_match and link.scope in {"CONTRACT", "RELATED"} else link
        for rule in LINE_RULES:
            if rule.field not in lines or not a.get(rule.field) or not b.get(rule.field):
                continue
            product_scope = replace(scope, scope="PRODUCT") if rule.kind == "price" else scope
            check = compare(rule, left, right, product_scope, group, a, b)
            if check and check.status != MISSING:
                if order_match:
                    check.subject = f"Đơn hàng {_line_key(a, 'line.order_no', folded)}"
                else:
                    indices = [next((e.line for values in row.values() for e in values if e.line is not None), None) for row in (a, b)]
                    if all(index is not None for index in indices):
                        check.subject = f"Dòng {indices[0] if indices[0] else 1} ↔ {indices[1] if indices[1] else 1}"
                results.append(check)
    goods_a, goods_b = (_line_evidence(source) for source in (left, right))
    if unpaired and goods_a and goods_b and pair in ({CONTRACT, INVOICE}, {INVOICE, PACKING}):
        results.append(Check("line.identity", "Phạm vi ghép dòng hàng", VERIFY, "INFO",
                             "Một số dòng chưa ghép duy nhất qua số đơn hàng, mã hàng hoặc mô tả. Có thể là giao từng phần hoặc gộp nhiều dòng.",
                             "Xác nhận mặt hàng và phạm vi từng đợt trước khi đối chiếu số lượng hoặc đơn giá.",
                             group, (left, right), goods_a[:12] + goods_b[:12]))
    return results


def _source_evidence(source: Source):
    for rows in source.fields.values():
        yield from rows
    for row in source.lines.values():
        for values in row.values():
            yield from values


_FOCUSED_INTERNAL = {"container_count", "invoice_line", "invoice_subtotal", "invoice_exclusive",
                     "invoice_inclusive", "packing.bundle_count", "packing.bundle_pieces", "packing.bundle_mbf"}


def evaluate(sources: list[Source], *, focused: bool = False) -> tuple[list[dict], list[Check]]:
    groups, links = group_sources(sources)
    pair_links = {frozenset((link.left, link.right)): link for link in links}
    group_data, checks = [], []
    sections_by_file: dict[int, list[tuple[Source, str]]] = defaultdict(list)
    for members in groups:
        group = f"lot-{members[0].key}"
        keys = {source.key for source in members}
        group_data.append({
            "id": group,
            "status": "LINKED" if len(members) > 1 else "UNLINKED",
            "documents": [source.as_dict() for source in members],
            "links": [{"left": link.left, "right": link.right, "signals": list(link.signals)}
                      for link in links if link.left in keys and link.right in keys],
        })
        for source in members:
            has_values = any(e.value for rows in source.fields.values() for e in rows) or any(
                e.value for line in source.lines.values() for rows in line.values() for e in rows
            )
            if source.status == "EXTRACTED" and has_values:
                checks.extend(check for check in internal_checks(source, group)
                              if not focused or check.rule in _FOCUSED_INTERNAL and check.status != MISSING)
                checks.extend(check for check in _bundle_totals(source, group) if not focused or check.status != MISSING)
                if source.section_id is not None and (not focused or source.doc_type in {CONTRACT, INVOICE, PACKING, BILL}):
                    sections_by_file[source.document_id].append((source, group))
            elif not focused:
                checks.append(Check(
                    "document.extraction", "Chứng từ chưa có kết quả trích xuất", MISSING, "INFO",
                    "Chưa có giá trị để đối chiếu từ chứng từ này.", "Trích xuất lại hoặc bổ sung dữ liệu từ nguồn.",
                    group, (source,),
                ))
        for left, right in combinations(members, 2):
            link = pair_links.get(frozenset((left.key, right.key)))
            if focused:
                checks.extend(_focused_pair(left, right, link, group))
                continue
            checks.extend(_cross_transport_dates(left, right, link, group))
            for rule in (*HEADER_RULES, *PARTY_RULES):
                if {left.doc_type, right.doc_type} <= rule.documents:
                    direct = link or (_volume_link(left, right, members, pair_links) if rule.kind == "volume" else None)
                    result = compare(rule, left, right, direct, group)
                    if result:
                        checks.append(result)
            if not {left.doc_type, right.doc_type} <= GOODS or not (left.lines or right.lines):
                continue
            if left.evidence("packing.bundle_order_no") or right.evidence("packing.bundle_order_no"):
                invoice = next((source for source in (left, right) if source.doc_type == INVOICE), None)
                packing = next((source for source in (left, right) if source.doc_type == PACKING), None)
                if invoice and packing:
                    checks.extend(_bundle_invoice_mbf(invoice, packing, group))
                continue
            pairs, ambiguous = match_lines(left, right)
            if ambiguous:
                checks.append(Check(
                    "line.identity", "Nhận diện dòng hàng", VERIFY if left.lines and right.lines else MISSING, "INFO",
                    "Có dòng chưa ghép duy nhất bằng SKU, quy cách hoặc mô tả. Có thể tách hoặc gộp dòng theo chứng từ.",
                    "Đối chiếu mã hàng và phạm vi trước khi so số lượng hoặc trị giá.", group, (left, right),
                    (_line_evidence(left) + _line_evidence(right))[:24],
                ))
            for a, b in pairs:
                for rule in LINE_RULES:
                    if {left.doc_type, right.doc_type} <= rule.documents:
                        result = compare(rule, left, right, link, group, a, b)
                        if result:
                            checks.append(result)
        if not focused:
            checks.extend(_partition_checks(members, group))

    for sections in sections_by_file.values():
        if len({group for _, group in sections}) < 2:
            continue
        documents = tuple(sorted((source for source, _ in sections), key=lambda source: source.first_page or 0))
        checks.append(Check(
            "bundle.document_link", "Cần xác minh liên kết giữa các chứng từ trong cùng file",
            VERIFY, "INFO",
            "Dữ liệu hiện có chưa đủ để xác nhận các chứng từ này thuộc cùng một lô hàng.",
            "Mở theo tiêu đề và dải trang, xác nhận số hóa đơn hoặc hợp đồng tham chiếu, booking hay số container.",
            None, documents, tuple(e for source in documents for e in _link_evidence(source))[:24],
        ))

    # When two transport sets remain separate, explain the ambiguity once per
    # pair of groups instead of treating every document in one group as a mismatch.
    for group_left, group_right in combinations(groups, 2):
        candidates = [
            (left, right) for left in group_left for right in group_right
            if left.doc_type in TRANSPORT - {MANIFEST} and right.doc_type in TRANSPORT - {MANIFEST}
            and left.status == right.status == "EXTRACTED"
            and _link_evidence(left) and _link_evidence(right)
        ]
        if not candidates:
            continue
        independent = next(((a, b) for a, b in candidates if confirmed_separate(a, b)), None)
        left, right = independent or candidates[0]
        checks.append(Check(
            "shipment.identity",
            "Hai nhóm có dấu hiệu thuộc các lô riêng" if independent else "Chưa đủ căn cứ để ghép hai nhóm vận tải",
            MATCH if independent else VERIFY, "INFO",
            "Vận đơn và container rời nhau, đồng thời có bằng chứng độc lập về tuyến hoặc giao dịch."
            if independent else
            "Vận đơn và container có thể tách theo HBL, MBL, đợt giao hoặc nhiều container trong cùng lô.",
            "" if independent else "Bổ sung booking, hóa đơn tham chiếu hoặc quan hệ MBL/HBL để xác nhận.",
            None, (left, right), _link_evidence(left) + _link_evidence(right),
        ))
    return group_data, checks
