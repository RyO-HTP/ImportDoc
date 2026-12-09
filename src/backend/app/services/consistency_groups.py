from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations

from .consistency_matrix import BILL, CONTRACT, CUSTOMS, CUSTOMS_KEYS, INVOICE, LC, LICENSE, MANIFEST, ORIGIN, PACKING, TRANSPORT
from .normalize import normalize_country, normalize_date

BILL_KEYS = ("transport.waybill_no", "transport.master_waybill_no", "transport.house_waybill_no", "transport.air_waybill_no")
BUYING_ROLES = ("party.buyer", "party.importer")
SELLING_ROLES = ("party.seller", "party.exporter")
TRADE_DOCUMENTS = {CONTRACT, INVOICE, PACKING}
ROUTE_KEYS = ("transport.loading_port", "transport.discharge_port")
CONTAINER_KEYS = ("transport.container_no", "line.container_no")
CONTAINER_PATTERN = re.compile(r"(?<![A-Z0-9])([A-Z]{4})[\s-]*([0-9]{7})(?![A-Z0-9])")
PLACEHOLDERS = {"", "-", "—", "N/A", "NA", "NONE", "NULL", "UNKNOWN", "KHÔNG RÕ", "KHÔNG ĐỌC ĐƯỢC"}
PORT_COUNTRIES = set("AE AU BE CA CN DE ES FR GB HK ID IN IT JP KR MY NL NZ SA SG TH TR TW US VN ZA".split())


def folded(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().upper()


def words(value: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", folded(value)))


def identifier(value: str) -> str:
    return re.sub(r"[\s./_-]+", "", folded(value))


def identifiers(value: str) -> set[str]:
    return {key for part in re.split(r"[,;\n|]+", value) if len(key := identifier(part)) >= 3 and key.isalnum()}


def company(value: str) -> str:
    # Country tags in parentheses are common in shipping labels. Explicit country
    # and tax-code conflicts are checked separately when matching commercial roles.
    country_tag = re.search(r"\s*\(([^()]+)\)\s*$", value)
    if country_tag and normalize_country(country_tag[1]):
        value = value[:country_tag.start()]
    name = words(value)
    name = re.sub(r"\b(?:INT L|INTL)\b", "INTERNATIONAL", name)
    name = re.sub(r"\b(?:COMPANY LIMITED|CO LIMITED|COMPANY LTD)\b", "CO LTD", name)
    name = re.sub(r"\bINCORPORATED\b", "INC", name)
    name = re.sub(r"\bJOINT STOCK COMPANY\b", "JSC", name)

    vietnamese = "".join(c for c in unicodedata.normalize("NFD", name) if not unicodedata.combining(c)).replace("Đ", "D")
    for legal, suffix in (("CONG TY TNHH ", " CO LTD"), ("CONG TY CO PHAN ", " JSC")):
        if vietnamese.startswith(legal):
            stem = vietnamese[len(legal):]
            if stem.startswith("QUOC TE "):
                stem = stem.removeprefix("QUOC TE ") + " INTERNATIONAL"
            return stem + suffix
    return name


def container_numbers(value: str) -> set[str]:
    return {owner + serial for owner, serial in CONTAINER_PATTERN.findall(folded(value))}


def port_code(value: str) -> str | None:
    code = identifier(value)
    if code[:2] in PORT_COUNTRIES and re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3}", code) and folded(value) == code:
        return code
    return None


@dataclass(frozen=True)
class Evidence:
    id: int
    key: str
    raw: str | None
    normalized: str | None
    page: int | None = None
    bbox: list[float] | None = None
    cell_ref: str | None = None
    grounded: bool = False
    review_status: str = "UNREVIEWED"
    provenance: str = "TEXT_LAYER"
    unit: str | None = None
    line: int | None = None
    confidence: float | None = None
    number_locale: str | None = None

    @property
    def value(self) -> str | None:
        value = self.normalized if self.review_status in {"EDITED", "CONFIRMED"} else (self.raw or self.normalized)
        if value and folded(value) not in PLACEHOLDERS:
            return value.strip()
        return None

    @property
    def value_locale(self) -> str | None:
        if self.review_status in {"EDITED", "CONFIRMED"} or not self.raw:
            return "period_decimal"
        return self.number_locale

    @property
    def trusted(self) -> bool:
        return self.grounded or self.review_status in {"EDITED", "CONFIRMED"}


@dataclass
class Source:
    document_id: int
    filename: str
    doc_type: str
    section_id: int | None = None
    first_page: int | None = None
    status: str = "EXTRACTED"
    fields: dict[str, list[Evidence]] = field(default_factory=lambda: defaultdict(list))
    lines: dict[int, dict[str, list[Evidence]]] = field(default_factory=dict)
    title: str | None = None
    last_page: int | None = None
    same_lot_confirmed: bool = False

    @property
    def key(self) -> str:
        return f"{self.document_id}:{self.section_id or 0}"

    def add(self, evidence: Evidence) -> None:
        key = CUSTOMS_KEYS.get(evidence.key, evidence.key) if self.doc_type in CUSTOMS else evidence.key
        if self.doc_type == INVOICE:
            key = {"document.doc_number": "invoice.identity", "document.issue_date": "invoice.date"}.get(key, key)
        if self.doc_type != INVOICE:
            key = {"reference.invoice_no": "invoice.identity", "reference.invoice_date": "invoice.date"}.get(key, key)
        if self.doc_type == CONTRACT and key == "document.doc_number":
            key = "contract.identity"
        if key == "reference.contract_no":
            key = "contract.identity"
        if key == "reference.origin_no" or (self.doc_type == ORIGIN and key == "document.doc_number"):
            key = "origin.identity"
        for doc_type, reference, identity in (
            (PACKING, "reference.packing_list_no", "packing.identity"),
            (LC, "reference.letter_of_credit_no", "lc.identity"),
            (LICENSE, "reference.license_no", "license.identity"),
        ):
            if key == reference or (self.doc_type == doc_type and key == "document.doc_number"):
                key = identity
        if self.doc_type in CUSTOMS and key == "license.number":
            key = "license.identity"
        if key.startswith("line.") and evidence.line is not None:
            self.lines.setdefault(evidence.line, defaultdict(list))[key].append(evidence)
        else:
            self.fields[key].append(evidence)

    def evidence(self, key: str) -> list[Evidence]:
        if key == "transport.containers":
            return [
                *self.fields.get("transport.container_no", ()),
                *(e for row in self.lines.values() for e in row.get("line.container_no", ())),
            ]
        return self.fields.get(key, [])

    def values(self, key: str, canonical=words, *, trusted=False) -> set:
        values = set()
        observed = [e for e in self.evidence(key) if e.value is not None]
        verified = [e for e in observed if e.trusted]
        selected = verified if trusted or (verified and key != "transport.containers") else observed
        for e in selected:
            converted = canonical(e.value)
            values.update(converted if isinstance(converted, set) else {converted} if converted else ())
        return values

    def as_dict(self) -> dict:
        return {"id": self.key, "document_id": self.document_id, "section_id": self.section_id,
                "filename": self.filename, "doc_type": self.doc_type, "page": self.first_page,
                "page_end": self.last_page, "title": self.title, "status": self.status,
                "same_lot_confirmed": self.same_lot_confirmed}


@dataclass(frozen=True)
class Link:
    left: str
    right: str
    strength: int
    signals: tuple[str, ...]
    scope: str


def _share(a: Source, b: Source, key: str, canonical=words) -> bool:
    return bool(a.values(key, canonical) & b.values(key, canonical))


def _disjoint(a: Source, b: Source, key: str, canonical=words, *, trusted=False) -> bool:
    left = a.values(key, canonical, trusted=trusted)
    right = b.values(key, canonical, trusted=trusted)
    return bool(left and right and left.isdisjoint(right))


def _shipper_or_consignee_agrees(a: Source, b: Source) -> bool:
    return any(_share(a, b, key, company) for key in ("party.shipper", "party.consignee"))


def confirmed_separate(a: Source, b: Source) -> bool:
    """Disjoint transport identifiers alone establish neither a split nor a conflict."""
    bill_a = set().union(*(a.values(k, identifiers) for k in BILL_KEYS))
    bill_b = set().union(*(b.values(k, identifiers) for k in BILL_KEYS))
    if not bill_a or not bill_b or not bill_a.isdisjoint(bill_b):
        return False
    if not _disjoint(a, b, "transport.containers", container_numbers):
        return False
    route_diff = all(_disjoint(a, b, key, port_code, trusted=True) for key in ROUTE_KEYS)
    parties_differ = all(_disjoint(a, b, key, company, trusted=True) for key in ("party.shipper", "party.consignee"))
    invoice_diff = _disjoint(a, b, "invoice.identity", identifiers, trusted=True)
    return (route_diff and not _shipper_or_consignee_agrees(a, b)) or (invoice_diff and parties_differ)


def _shared_bill(a: Source, b: Source) -> bool:
    # Generic B/L can be the typed HBL in another document. Explicitly
    # different levels alone do not identify the same consignment.
    left = a.values(BILL_KEYS[0], identifiers)
    right = b.values(BILL_KEYS[0], identifiers)
    if left & right:
        return True
    return bool((left & b.values(BILL_KEYS[2], identifiers)) or (right & a.values(BILL_KEYS[2], identifiers)))


def _line_codes(source: Source) -> set[str]:
    return {
        identifier(e.value) for line in source.lines.values() for e in line.get("line.sku", ())
        if e.value and e.trusted
    }


def _same_commercial_side(a: Source, b: Source, roles: tuple[str, ...]) -> bool:
    for left_role in roles:
        left_names = a.values(left_role, company)
        tax_a = a.values(f"{left_role}.tax_code", identifiers, trusted=True)
        country_a = a.values(f"{left_role}.country_code", normalize_country, trusted=True)
        for right_role in roles:
            tax_b = b.values(f"{right_role}.tax_code", identifiers, trusted=True)
            country_b = b.values(f"{right_role}.country_code", normalize_country, trusted=True)
            if (tax_a and tax_b and tax_a.isdisjoint(tax_b)) or (country_a and country_b and country_a.isdisjoint(country_b)):
                continue
            if (tax_a & tax_b and country_a & country_b) or left_names & b.values(right_role, company):
                return True
    return False


def _order_numbers(source: Source) -> set[str]:
    values = source.values("packing.bundle_order_no", identifiers)
    for row in source.lines.values():
        for evidence in row.get("line.order_no", ()):
            if evidence.value:
                values.update(identifiers(evidence.value))
    return values


def _printed_numbers(source: Source) -> set[str]:
    # The same printed identifier may appear on different document types in a
    # bundled transaction. This is context for linking, separate from references.
    return {number for rows in source.fields.values() for evidence in rows
            if evidence.key == "document.doc_number" and evidence.value for number in identifiers(evidence.value)}


def _issue_dates(source: Source) -> set[str]:
    return source.values("invoice.date" if source.doc_type == INVOICE else "document.issue_date", normalize_date)


def pair_link(a: Source, b: Source) -> Link | None:
    if a.status != "EXTRACTED" or b.status != "EXTRACTED":
        return None
    if MANIFEST in (a.doc_type, b.doc_type):
        bill_a, bill_b = ({number for value in source.evidence(BILL_KEYS[0]) if value.value
                          for number in identifiers(value.value)} for source in (a, b))
        if {a.doc_type, b.doc_type} == {BILL, MANIFEST} and bill_a == bill_b and len(bill_a) == 1:
            return Link(a.key, b.key, 5, ("Cùng một số B/L ghi rõ trên Manifest",), "TRANSPORT")
        return None
    same_invoice = _share(a, b, "invoice.identity", identifiers)
    same_house = _share(a, b, BILL_KEYS[2], identifiers)
    same_bill = _shared_bill(a, b)
    same_master = _share(a, b, BILL_KEYS[1], identifiers)
    same_container = _share(a, b, "transport.containers", container_numbers)
    same_booking = _share(a, b, "transport.booking_no", identifiers)
    same_buyer = _same_commercial_side(a, b, BUYING_ROLES)
    same_seller = _same_commercial_side(a, b, SELLING_ROLES)
    matching_parties = same_buyer and same_seller
    same_shipping_party = _shipper_or_consignee_agrees(a, b)
    same_party = same_buyer or same_seller or same_shipping_party
    same_route = all(_share(a, b, key) for key in ROUTE_KEYS)
    same_po = _share(a, b, "reference.po_no", identifiers)
    same_contract = _share(a, b, "contract.identity", identifiers)
    orders_a, orders_b = _order_numbers(a), _order_numbers(b)
    same_order = bool(orders_a & orders_b)
    same_bundle = a.document_id == b.document_id and a.section_id is not None and b.section_id is not None
    distinct_trade_types = a.doc_type != b.doc_type and {a.doc_type, b.doc_type} <= TRADE_DOCUMENTS
    same_issue_day = matching_parties and bool(_issue_dates(a) & _issue_dates(b))
    distinct_orders = bool(orders_a and orders_b and not same_order)
    distinct_movements = (_disjoint(a, b, "transport.booking_no", identifiers, trusted=True)
                          and _disjoint(a, b, "transport.containers", container_numbers, trusted=True))
    compatible_trade = distinct_trade_types and not (distinct_orders or distinct_movements)
    same_printed_number = same_bundle and compatible_trade and bool(_printed_numbers(a) & _printed_numbers(b))
    role_scope = matching_parties and compatible_trade
    same_certificate = _share(a, b, "origin.identity", identifiers) and ORIGIN in (a.doc_type, b.doc_type)
    named_links = tuple(label for key, label in (
        ("packing.identity", "Packing List tham chiếu"), ("lc.identity", "L/C tham chiếu"),
        ("license.identity", "Giấy phép tham chiếu"),
    ) if _share(a, b, key, identifiers))
    same_air = _share(a, b, "transport.air_waybill_no", identifiers)
    conflicting_invoices = _disjoint(a, b, "invoice.identity", identifiers, trusted=True)
    conflicting_houses = _disjoint(a, b, BILL_KEYS[2], identifiers, trusted=True)
    if a.doc_type == b.doc_type == INVOICE and _disjoint(a, b, "party.seller", company, trusted=True):
        return None
    if conflicting_houses and not same_invoice:
        return None
    if conflicting_invoices and not (same_house or (same_bill and same_party)):
        return None

    signals = tuple(
        label for present, label in (
            (same_invoice, "Số hóa đơn tham chiếu"), (same_house, "HBL"), (same_bill, "B/L"),
            (same_master, "MBL"), (same_container, "Container"), (same_booking, "Booking"),
            (same_buyer, "Cùng bên mua hoặc nhập khẩu"), (same_seller, "Cùng bên bán hoặc xuất khẩu"),
            (same_shipping_party, "Cùng shipper hoặc consignee"), (same_route, "Cùng cặp cảng"),
            (same_po, "PO"), (same_contract, "Hợp đồng"), (same_certificate, "C/O tham chiếu"),
            (same_order, "Số đơn hàng"), (same_printed_number, "Trùng số ghi trên các loại chứng từ trong cùng file"),
            (same_issue_day, "Cùng ngày phát hành"),
        ) if present
    ) + named_links + (("AWB",) if same_air else ())
    if CONTRACT in (a.doc_type, b.doc_type):
        if (same_invoice or same_contract or (same_po and same_party)
                or (same_printed_number and (same_buyer or same_seller))
                or (same_bundle and role_scope)):
            return Link(a.key, b.key, 2, signals, "CONTRACT")
        return None
    if same_house or same_bill or same_air:
        # A consolidated box can contain many HBLs. Matching at the same level
        # establishes scope only when there is no conflicting invoice or HBL.
        scope = "TRANSPORT" if not (conflicting_invoices or conflicting_houses) else "RELATED"
        return Link(a.key, b.key, 5, signals, scope)
    if same_invoice:
        return Link(a.key, b.key, 5, signals, "INVOICE")
    if PACKING in (a.doc_type, b.doc_type) and (a.doc_type in TRANSPORT or b.doc_type in TRANSPORT):
        boxes = a.values("transport.containers", container_numbers)
        if (boxes and boxes == b.values("transport.containers", container_numbers)
                and _share(a, b, "transport.vessel") and _share(a, b, "transport.voyage")):
            return Link(a.key, b.key, 4, signals + ("Cùng danh sách container, tàu và chuyến",), "CONTAINERS")
    if same_order and (same_container or same_buyer or same_seller):
        return Link(a.key, b.key, 4, signals, "RELATED")
    if role_scope and (same_bundle or (same_issue_day and same_route)):
        return Link(a.key, b.key, 3, signals, "RELATED")
    if named_links and (same_party or same_container):
        return Link(a.key, b.key, 4, signals, "RELATED")
    if same_certificate and (same_party or same_container):
        return Link(a.key, b.key, 4, signals, "RELATED")
    if same_container and (same_booking or same_master or same_party or same_route):
        return Link(a.key, b.key, 4, signals, "RELATED")
    if same_booking and (same_party or same_route):
        return Link(a.key, b.key, 3, signals, "RELATED")
    if same_po and same_party and (_line_codes(a) & _line_codes(b)):
        return Link(a.key, b.key, 3, signals + ("Mã mặt hàng",), "RELATED")
    if {a.doc_type, b.doc_type} == {INVOICE, PACKING} and same_party and compatible_trade:
        invoice, packing = (a, b) if a.doc_type == INVOICE else (b, a)
        if invoice.values("invoice.identity", identifiers) & packing.values("packing.identity", identifiers):
            return Link(a.key, b.key, 3, signals + ("Số chứng từ trùng hóa đơn cần xác minh vai trò",), "RELATED")
    return None


def group_sources(sources: list[Source]) -> tuple[list[list[Source]], list[Link]]:
    members = {source.key: [source] for source in sources}
    owner = {source.key: source.key for source in sources}
    links = []
    forbidden = set()
    for a, b in combinations(sources, 2):
        link = pair_link(a, b)
        if (a.document_id == b.document_id and a.same_lot_confirmed and b.same_lot_confirmed
                and a.status == b.status == "EXTRACTED"):
            links.append(Link(a.key, b.key, 10, ("Cùng lô theo xác nhận của người dùng",) + (link.signals if link else ()),
                              link.scope if link and link.scope != "CONTRACT" else "RELATED"))
            continue
        if link:
            links.append(link)
        commercial_split = (_disjoint(a, b, BILL_KEYS[2], identifiers, trusted=True)
                            and _disjoint(a, b, "invoice.identity", identifiers, trusted=True)
                            and not _shipper_or_consignee_agrees(a, b))
        common_anchor = any(_share(a, b, key, identifiers) for key in ("invoice.identity", "transport.booking_no"))
        if commercial_split or (confirmed_separate(a, b) and not common_anchor):
            forbidden.add(frozenset((a.key, b.key)))
    accepted: list[Link] = []

    def join(link: Link) -> None:
        left, right = owner[link.left], owner[link.right]
        if left == right:
            accepted.append(link)
            return
        if any(frozenset((a.key, b.key)) in forbidden for a in members[left] for b in members[right]):
            return
        members[left].extend(members.pop(right))
        for source in members[left]:
            owner[source.key] = left
        accepted.append(link)

    for link in sorted(links, key=lambda value: (-value.strength, value.left, value.right)):
        if link.scope != "CONTRACT":
            join(link)

    contract_links: dict[str, list[Link]] = defaultdict(list)
    contracts = {source.key for source in sources if source.doc_type == CONTRACT}
    for link in links:
        if link.scope == "CONTRACT":
            contract_links[link.left if link.left in contracts else link.right].append(link)
    for key, candidates in sorted(contract_links.items()):
        targets = {owner[link.right if link.left == key else link.left] for link in candidates}
        if len(targets) == 1:
            for link in candidates:
                join(link)

    groups = [sorted(components, key=lambda source: source.key) for components in members.values()]
    return sorted(groups, key=lambda components: (min(s.document_id for s in components), components[0].key)), accepted
