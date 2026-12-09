from __future__ import annotations

import asyncio
import hashlib
import json
from collections import defaultdict
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import ConsistencyFinding, ConsistencyRun, Document, DocumentSection, ExtractedField, LineItem, Shipment
from .consistency_groups import Evidence, Source, container_numbers
from .consistency_matrix import SUPPORTED, TRANSPORT, customs_matrix
from .consistency_rules import MATCH, MISMATCH, MISSING, NOT_APPLICABLE, VERIFY, Check, evaluate
from .normalize import normalize_country, number_to_str, parse_trade_decimal
from .duplicates import DUPLICATE_KEYS, distinct_transport_scope
from .fields import ALL_FIELD_SPECS
from .excel_reader import unique_cell_ref, workbook_cells
from .party_fields import party_address_evidence
from .readiness import build_readiness
from .section_details import describe_sections, section_for_field
from .source_layout import page_words
from .transport_volume import cargo_volume_column, split_volume

RULES_VERSION = 16
# Keep document review decisions tied to unchanged evidence across rule releases.
READINESS_SNAPSHOT_VERSION = 12
RISK_ORDER = {"ERROR": 0, "WARNING": 1, "INFO": 2}
STATUS_ORDER = {MISMATCH: 0, VERIFY: 1, MISSING: 2, MATCH: 3, NOT_APPLICABLE: 4}
EXCLUDED_STATUSES = {"SUPERSEDED_BY", "IS_DUPLICATE_OF"}


async def collect_sources(session: AsyncSession, shipment_id: int) -> list[Source]:
    docs = (await session.execute(
        select(Document).where(Document.shipment_id == shipment_id).order_by(Document.id)
    )).scalars().all()
    active = {doc.id: doc for doc in docs if doc.status not in EXCLUDED_STATUSES}
    historical_duplicates = [
        doc for doc in docs if doc.doc_type in SUPPORTED and doc.status == "IS_DUPLICATE_OF"
        and doc.duplicate_of_id in active and active[doc.duplicate_of_id].doc_type == doc.doc_type
    ]
    if historical_duplicates:
        candidates = {doc.id for doc in historical_duplicates} | {doc.duplicate_of_id for doc in historical_duplicates}
        identity_rows = (await session.execute(
            select(ExtractedField.document_id, ExtractedField.field_key, ExtractedField.raw_value, ExtractedField.normalized_value)
            .where(ExtractedField.document_id.in_(candidates), ExtractedField.field_key.in_(DUPLICATE_KEYS))
        )).all()
        identities: dict[int, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        for doc_id, key, raw, normalized in identity_rows:
            if value := normalized or raw:
                identities[doc_id][key].add(value)
        for doc in historical_duplicates:
            first, second = identities[doc.id], identities[doc.duplicate_of_id]
            if doc.doc_type not in TRANSPORT:
                first = {"document.doc_number": first.get("document.doc_number", set())}
                second = {"document.doc_number": second.get("document.doc_number", set())}
            if distinct_transport_scope(first, second):
                active[doc.id] = doc
    if not active:
        return []
    sections = (await session.execute(
        select(DocumentSection).where(DocumentSection.document_id.in_(active)).order_by(DocumentSection.page_start)
    )).scalars().all()
    sources_by_doc: dict[int, list[Source]] = defaultdict(list)
    sections_by_doc: dict[int, list[DocumentSection]] = defaultdict(list)
    by_section: dict[int, Source] = {}
    def status_of(doc: Document) -> str:
        return "EXTRACTED" if doc.status == "IS_DUPLICATE_OF" else doc.status

    for section in sections:
        sections_by_doc[section.document_id].append(section)
    for doc in active.values():
        doc_sections = sections_by_doc.get(doc.id, [])
        if doc_sections:
            supported = [section for section in doc_sections if section.section_type in SUPPORTED]
            descriptions, _ = await asyncio.to_thread(describe_sections, supported, doc.storage_path)
            for section in descriptions:
                source = Source(
                    doc.id, doc.filename, section["doc_type"], section["id"], section["page_start"],
                    status_of(doc), title=section["title"], last_page=section["page_end"],
                    same_lot_confirmed=bool(doc.same_lot_confirmed),
                )
                sources_by_doc[doc.id].append(source)
                by_section[section["id"]] = source
        elif doc.doc_type in SUPPORTED or doc.status != "EXTRACTED":
            sources_by_doc[doc.id].append(
                Source(doc.id, doc.filename, doc.doc_type or "OTHER", first_page=1 if doc.page_count else None, status=status_of(doc))
            )

    rows = (await session.execute(
        select(ExtractedField, LineItem.seq)
        .outerjoin(LineItem, ExtractedField.line_item_id == LineItem.id)
        .where(ExtractedField.document_id.in_(active))
        .order_by(ExtractedField.id)
    )).all()
    workbook_documents = {
        field.document_id for field, _ in rows
        if field.provenance_type == "CELL" and field.raw_value and not field.cell_ref
    }
    workbook_locations = {
        doc_id: await asyncio.to_thread(workbook_cells, active[doc_id].storage_path)
        for doc_id in workbook_documents
    }
    fields_by_document: dict[int, list[ExtractedField]] = defaultdict(list)
    for field, _ in rows:
        fields_by_document[field.document_id].append(field)
    party_boxes: dict[int, list[float]] = {}
    redundant_addresses: set[int] = set()
    for document_id, fields in fields_by_document.items():
        boxes, redundant = await asyncio.to_thread(party_address_evidence, active[document_id].storage_path, fields)
        party_boxes.update(boxes)
        redundant_addresses.update(redundant)
    for field, seq in rows:
        if id(field) in redundant_addresses:
            continue
        doc_sections = sections_by_doc.get(field.document_id, [])
        if doc_sections:
            section = section_for_field(doc_sections, field)
            source = by_section.get(section.id) if section is not None else None
        else:
            source = next(iter(sources_by_doc[field.document_id]), None)
        if source is not None and source.status == "EXTRACTED":
            spec = ALL_FIELD_SPECS.get(field.field_key)
            recovered_cell = (unique_cell_ref(workbook_locations.get(field.document_id, {}), field.raw_value,
                                              spec.label_vi if spec else None)
                              if field.provenance_type == "CELL" and not field.cell_ref else None)
            cell_ref = field.cell_ref or recovered_cell
            source.add(Evidence(
                id=field.id, key=field.field_key, raw=field.raw_value, normalized=field.normalized_value,
                page=field.page, bbox=party_boxes.get(id(field), field.bbox), cell_ref=cell_ref,
                grounded=field.grounding_verified or bool(recovered_cell and field.provenance_type == "CELL"),
                review_status=field.review_status,
                provenance=field.provenance_type, unit=field.unit,
                line=seq if field.line_item_id is not None else None,
                confidence=round(float(field.confidence), 4) if field.confidence is not None else None,
                number_locale=field.number_locale,
            ))
    sources = [source for doc_id in sorted(active) for source in sources_by_doc[doc_id]]
    for source in sources:
        path = active[source.document_id].storage_path
        if source.doc_type in TRANSPORT and path:
            await asyncio.to_thread(_locate_printed_volume_total, source, Path(path))
    return sources


def _locate_printed_volume_total(source: Source, path: Path) -> None:
    key = "transport.volume_cbm"
    candidates = [row for row in source.evidence(key) if row.value]
    if not candidates or any(row.review_status in {"EDITED", "CONFIRMED"} for row in candidates):
        return
    single = len({split_volume(row.value)[0] for row in candidates}) == 1
    multi_container = len(source.values("transport.containers", container_numbers)) > 1
    if single and not multi_container and (all(split_volume(row.value)[1] for row in candidates)
                                           or any(row.value for row in source.evidence("transport.volume_unit"))):
        return
    pages = {page: cargo_volume_column(page_words(path, page - 1))
             for page in {row.page for row in candidates if row.page is not None and row.page > 0}}
    selected = []
    for row in candidates:
        total, cells = pages.get(row.page, (None, []))
        number, _ = split_volume(row.value)
        if total and number == total.number:
            row = replace(row, bbox=list(total.word.box), grounded=True, unit=total.unit,
                          confidence=total.word.confidence)
        elif multi_container and len(cells) > 1 and any(cell.number == number for cell in cells):
            continue
        selected.append(row)
    source.fields[key] = selected


def all_evidence(source: Source):
    for rows in source.fields.values():
        yield from rows
    for line in source.lines.values():
        for rows in line.values():
            yield from rows


def input_hash(sources: list[Source], version: int = RULES_VERSION) -> str:
    payload = [
        (source.as_dict(), [asdict(e) for e in sorted(all_evidence(source), key=lambda row: row.id)])
        for source in sources
    ]
    return hashlib.sha256(json.dumps([version, payload], ensure_ascii=False, sort_keys=True).encode()).hexdigest()


async def _latest_run(session: AsyncSession, shipment_id: int) -> ConsistencyRun | None:
    return (await session.execute(
        select(ConsistencyRun).where(ConsistencyRun.shipment_id == shipment_id)
        .order_by(ConsistencyRun.id.desc()).limit(1)
    )).scalar_one_or_none()


def _signature(check: Check, source_by_field: dict[int, Source]) -> list:
    locators = sorted({
        (source_by_field[e.id].key, e.key, e.line if e.line is not None else -1, e.value or "")
        for e in check.evidence
    })
    return [check.rule, check.status, sorted(s.key for s in check.sources), locators, check.calculated_value]


def _signature_key(signature) -> str:
    return json.dumps(signature, ensure_ascii=False, sort_keys=True)


async def run_consistency_check(session: AsyncSession, _llm, shipment_id: int, force: bool = False) -> ConsistencyRun:
    # The rule engine does no network I/O. Serialize replace/dismiss writes
    # across API and worker while taking the same evidence snapshot.
    await session.commit()
    if session.get_bind().dialect.name == "sqlite":
        await session.execute(text("BEGIN IMMEDIATE"))
    else:
        await session.execute(select(Shipment.id).where(Shipment.id == shipment_id).with_for_update())
    sources = await collect_sources(session, shipment_id)
    digest = input_hash(sources)
    latest = await _latest_run(session, shipment_id)
    if not force and latest is not None and latest.status == "DONE" and latest.input_hash == digest:
        await session.commit()
        return latest

    groups, checks = evaluate(sources, focused=True)
    run = ConsistencyRun(
        shipment_id=shipment_id, status="DONE", input_hash=digest,
        details={"rules_version": RULES_VERSION, "groups": groups},
        finding_count=sum(check.severity != "INFO" for check in checks),
    )
    session.add(run)
    await session.flush()
    previous = (await session.execute(
        select(ConsistencyFinding).where(ConsistencyFinding.shipment_id == shipment_id, ConsistencyFinding.dismissed.is_(True))
    )).scalars().all()
    dismissed = {_signature_key(row.signature): row for row in previous if row.signature}
    await session.execute(delete(ConsistencyFinding).where(ConsistencyFinding.shipment_id == shipment_id))
    source_by_field = {e.id: source for source in sources for e in all_evidence(source)}
    for check in checks:
        signature = _signature(check, source_by_field)
        prior = dismissed.get(_signature_key(signature))
        session.add(ConsistencyFinding(
            run_id=run.id, shipment_id=shipment_id, severity=check.severity, category=check.rule,
            title=check.title, explanation=check.reason, field_ids=list(dict.fromkeys(e.id for e in check.evidence)),
            signature=signature, details=check.metadata(), dismissed=prior is not None,
            dismiss_note=prior.dismiss_note if prior else None, dismissed_at=prior.dismissed_at if prior else None,
        ))
    await session.commit()
    return run


def _run_dict(run: ConsistencyRun | None) -> dict | None:
    if run is None:
        return None
    return {
        "id": run.id, "status": run.status, "error": run.error, "finding_count": run.finding_count,
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


def _value_payload(source: Source, evidence: Evidence) -> dict:
    spec = ALL_FIELD_SPECS.get(evidence.key)
    normalized = evidence.normalized
    if evidence.key.endswith("country_code"):
        normalized = normalize_country(evidence.value)
    elif spec and spec.kind in {"decimal", "int"}:
        normalized = number_to_str(parse_trade_decimal(evidence.value, evidence.value_locale))
    return {
        "field_id": evidence.id, "source_id": source.key, "document_id": source.document_id,
        "filename": source.filename, "doc_type": source.doc_type, "page": evidence.page, "bbox": evidence.bbox,
        "cell_ref": evidence.cell_ref, "field_key": evidence.key, "value": evidence.value,
        "raw_value": evidence.raw, "normalized_value": normalized, "confidence": evidence.confidence,
        "label": spec.label_vi if spec else evidence.key,
        "trusted": evidence.trusted, "provenance": evidence.provenance, "line": evidence.line,
    }


async def consistency_report(session: AsyncSession, shipment_id: int) -> dict:
    run = await _latest_run(session, shipment_id)
    counts = {"error": 0, "warning": 0}
    status_counts = {key: 0 for key in STATUS_ORDER}
    groups, findings = [], []
    stale = False
    sources = await collect_sources(session, shipment_id)
    snapshot = input_hash(sources)
    if run is not None:
        stale = run.input_hash != snapshot
        if not stale and run.details:
            groups = run.details["groups"]
            evidence = {e.id: (source, e) for source in sources for e in all_evidence(source)}
            rows = (await session.execute(
                select(ConsistencyFinding).where(ConsistencyFinding.run_id == run.id)
            )).scalars().all()
            for row in sorted(rows, key=lambda item: (
                RISK_ORDER[item.severity], STATUS_ORDER[item.details["status"]], item.id,
            )):
                values = [_value_payload(*evidence[fid]) for fid in row.field_ids if fid in evidence]
                record = {
                    "id": row.id, "severity": row.severity, "category": row.category, "title": row.title,
                    "explanation": row.explanation, "dismissed": row.dismissed, "dismiss_note": row.dismiss_note,
                    "values": values, **row.details,
                }
                if not row.dismissed:
                    status_counts[record["status"]] += 1
                    if row.severity in ("ERROR", "WARNING"):
                        counts[row.severity.lower()] += 1
                findings.append(record)
    readiness = await build_readiness(session, shipment_id, sources, findings, input_hash(sources, READINESS_SNAPSHOT_VERSION),
                                      bool(run and not stale and run.status == "DONE"), _value_payload)
    return {"run": _run_dict(run), "stale": stale, "findings": findings, "counts": counts,
            "status_counts": status_counts, "groups": groups, "matrix": customs_matrix(), "readiness": readiness}


async def dismiss_finding(session: AsyncSession, finding: ConsistencyFinding, note: str | None) -> None:
    finding.dismissed = True
    finding.dismiss_note = note
    finding.dismissed_at = datetime.now(timezone.utc)
