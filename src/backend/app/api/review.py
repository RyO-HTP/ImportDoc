from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record_audit
from ..deps import get_session
from ..models import Document, DocumentSection, ExtractedField, FieldValueHistory, LineItem, Party, DocumentParty, Shipment
from ..services.fields import ALL_FIELD_SPECS
from ..services.commercial_table import commercial_table_headings
from ..services.excel_reader import unique_cell_ref, workbook_cells
from ..services.job_runner import refresh_shipment_status
from ..services.labeled_hs import HS_FIELDS, HS_TYPES, hs_digits, read_labeled_hs
from ..services.party_fields import party_address_evidence
from ..services.section_details import describe_sections, section_for_field
from ..services.source_layout import page_words
from ..services.normalize import normalize_country, normalize_currency, normalize_date, normalize_unit, parse_trade_decimal, number_to_str

router = APIRouter(tags=["review"])


def _table_headings(path: str, pages: set[int]) -> list[dict]:
    result = []
    pdf = Path(path)
    for page in sorted(pages):
        headings = commercial_table_headings(page_words(pdf, page - 1, allow_ocr=False))
        if not headings:
            headings = commercial_table_headings(page_words(pdf, page - 1))
        result.extend({"page": page, "title": title, "bbox": box} for title, box in headings)
    return result


def _printed_hs_codes(path: str, pages: set[int], ocr_pages: set[int]) -> list[dict]:
    result = []
    pdf = Path(path)
    for page in sorted(pages):
        codes = read_labeled_hs(page_words(pdf, page - 1, allow_ocr=False))
        if not codes and page in ocr_pages:
            codes = read_labeled_hs(page_words(pdf, page - 1))
        result.extend({"value": code.text, "page": page, "bbox": list(code.box)} for code in codes)
    return result


class FieldPatch(BaseModel):
    value: str | None = None
    reason: str | None = None


def _recompute_normalized(field_key: str, value: str | None, existing_unit: str | None) -> tuple[str | None, str | None]:
    spec = ALL_FIELD_SPECS.get(field_key)
    if spec is None or value is None:
        return value, existing_unit
    if spec.kind == "date":
        parsed = normalize_date(value)
        return (parsed if parsed else value), None
    if spec.kind == "currency":
        return normalize_currency(value) or value, None
    if spec.kind == "unit":
        return normalize_unit(value) or value, None
    if spec.kind == "country" or field_key.endswith("country_code"):
        return normalize_country(value), None
    if spec.kind in {"decimal", "int"}:
        num = parse_trade_decimal(value)
        if num is not None and spec.kind == "int" and num != num.to_integral_value():
            num = None
        return number_to_str(num), existing_unit
    return value, None


def serialize_field(f: ExtractedField) -> dict:
    spec = ALL_FIELD_SPECS.get(f.field_key)
    return {
        "id": f.id,
        "document_id": f.document_id,
        "line_item_id": f.line_item_id,
        "field_key": f.field_key,
        "label_vi": spec.label_vi if spec else f.field_key,
        "raw_value": f.raw_value,
        "normalized_value": f.normalized_value,
        "unit": None if f.field_key in {"transport.gross_weight_kg", "transport.net_weight_kg", "transport.volume_cbm"} else f.unit,
        "page": f.page,
        "bbox": f.bbox,
        "cell_ref": f.cell_ref,
        "confidence": float(f.confidence) if f.confidence is not None else None,
        "provenance_type": f.provenance_type,
        "grounding_verified": f.grounding_verified,
        "review_status": f.review_status,
        "critical": f.critical,
        "section_id": f.section_id,
        "section_type": f.section_type,
        "source_row_index": f.source_row_index,
    }


@router.get("/shipments/{shipment_id}/extractions")
async def get_extractions(shipment_id: int, session: AsyncSession = Depends(get_session)):
    shipment = await session.get(Shipment, shipment_id)
    if shipment is None:
        raise HTTPException(404, "Không tìm thấy shipment")
    docs = (await session.execute(select(Document).where(Document.shipment_id == shipment_id))).scalars().all()
    out = []
    for doc in docs:
        sections = (await session.execute(
            select(DocumentSection).where(DocumentSection.document_id == doc.id).order_by(DocumentSection.page_start)
        )).scalars().all()
        descriptions, pages = await asyncio.to_thread(describe_sections, sections, doc.storage_path)
        fields = (
            await session.execute(
                select(ExtractedField)
                .where(ExtractedField.document_id == doc.id)
                .order_by(ExtractedField.line_item_id.is_(None).desc(), ExtractedField.id)
            )
        ).scalars().all()
        items = (await session.execute(select(LineItem).where(LineItem.document_id == doc.id).order_by(LineItem.seq))).scalars().all()
        contract_sections = {section.id for section in sections if section.section_type == "SALES_CONTRACT_PO"}
        contract_pages = {field.page for field in fields if field.page and field.line_item_id is not None
                          and (field.section_id in contract_sections or field.section_type == "SALES_CONTRACT_PO"
                               or (not sections and doc.doc_type == "SALES_CONTRACT_PO"))}
        tables = await asyncio.to_thread(_table_headings, doc.storage_path, contract_pages) if contract_pages else []
        is_notice = doc.doc_type == "ARRIVAL_NOTICE" or any(section.section_type == "ARRIVAL_NOTICE" for section in sections)
        boxes, redundant = await asyncio.to_thread(party_address_evidence, doc.storage_path, fields,
                                                    locate_parties=is_notice and doc.status == "EXTRACTED")
        fields = [field for field in fields if id(field) not in redundant]
        payloads = {f.id: serialize_field(f) for f in fields}
        for field in fields:
            if id(field) in boxes:
                payloads[field.id]["bbox"] = boxes[id(field)]
        if sections:
            for f in fields:
                section = section_for_field(sections, f)
                payloads[f.id]["section_id"] = section.id if section is not None else None
        printed_hs = []
        if doc.status == "EXTRACTED" and doc.file_ext.lower() == ".pdf":
            hs_pages = {page for section in sections if section.section_type in HS_TYPES
                        for page in range(section.page_start + 1, section.page_end + 2)}
            if not sections and doc.doc_type in HS_TYPES:
                hs_pages = set(range(1, (doc.page_count or 0) + 1))
            hs_fields = [f for f in fields if f.field_key in HS_FIELDS and hs_digits(f.raw_value) is not None and f.page]
            ocr_pages = {f.page for f in hs_fields}
            printed_hs = await asyncio.to_thread(_printed_hs_codes, doc.storage_path, hs_pages | ocr_pages, ocr_pages)
            for field in hs_fields:
                if payloads[field.id]["bbox"] or field.review_status == "EDITED":
                    continue
                anchors = [code["bbox"] for code in printed_hs
                           if code["page"] == field.page and hs_digits(code["value"]) == hs_digits(field.raw_value)]
                if len(anchors) == 1:
                    payloads[field.id]["bbox"] = anchors[0]
        unlocated = [f for f in fields if f.provenance_type == "CELL" and f.raw_value and not f.cell_ref]
        if unlocated:
            locations = await asyncio.to_thread(workbook_cells, doc.storage_path)
            for f in unlocated:
                spec = ALL_FIELD_SPECS.get(f.field_key)
                if ref := unique_cell_ref(locations, f.raw_value, spec.label_vi if spec else None):
                    payloads[f.id]["cell_ref"] = ref
                    payloads[f.id]["grounding_verified"] = True
        out.append(
            {
                "document": {
                    "id": doc.id,
                    "filename": doc.filename,
                    "doc_type": doc.doc_type,
                    "doc_type_source": doc.doc_type_source,
                    "status": doc.status,
                    "page_count": doc.page_count,
                    "has_text_layer": doc.has_text_layer,
                    "duplicate_of_id": doc.duplicate_of_id,
                    "version_note": doc.version_note,
                    "same_lot_confirmed": bool(doc.same_lot_confirmed),
                    "error": doc.error,
                    "pages": pages,
                },
                "sections": descriptions,
                "table_headings": tables,
                "printed_hs_codes": printed_hs,
                "fields": [payloads[f.id] for f in fields if f.line_item_id is None],
                "line_items": [
                    {
                        "id": item.id,
                        "seq": item.seq,
                        "description": item.description,
                        "raw_description": item.raw_description,
                        "spec": item.spec,
                        "quantity": str(item.quantity) if item.quantity is not None else None,
                        "unit": item.unit,
                        "unit_price": str(item.unit_price) if item.unit_price is not None else None,
                        "amount": str(item.amount) if item.amount is not None else None,
                        "fields": [payloads[f.id] for f in fields if f.line_item_id == item.id],
                    }
                    for item in items
                ],
            }
        )
    return {"shipment_id": shipment_id, "documents": out}


@router.patch("/shipments/{shipment_id}/fields/{field_id}")
async def patch_field(
    shipment_id: int,
    field_id: int,
    body: FieldPatch,
    session: AsyncSession = Depends(get_session),
):
    field = await session.get(ExtractedField, field_id)
    if field is None:
        raise HTTPException(404, "Không tìm thấy trường dữ liệu")
    doc = await session.get(Document, field.document_id)
    if doc is None or doc.shipment_id != shipment_id:
        raise HTTPException(400, "Trường dữ liệu không thuộc shipment này")

    old_value = field.normalized_value
    normalized, unit = _recompute_normalized(field.field_key, body.value, field.unit)
    if body.value is not None and normalized is None:
        raise HTTPException(422, "Giá trị chưa xác định. Hãy nhập mã ISO hoặc số với dấu thập phân rõ ràng.")
    field.normalized_value = normalized
    field.unit = unit
    field.review_status = "CONFIRMED" if normalized == old_value else "EDITED"
    field.grounding_verified = field.grounding_verified and normalized == old_value

    session.add(
        FieldValueHistory(
            field_id=field.id,
            old_value=old_value,
            new_value=normalized,
            actor="local-user",
            reason=body.reason,
        )
    )
    record_audit(
        session,
        "field",
        field.id,
        "FIELD_EDITED",
        payload={"field_key": field.field_key, "old": old_value, "new": normalized, "reason": body.reason},
    )
    await refresh_shipment_status(session, shipment_id)
    await session.commit()
    return serialize_field(field)


@router.post("/shipments/{shipment_id}/fields/{field_id}/confirm")
async def confirm_field(shipment_id: int, field_id: int, session: AsyncSession = Depends(get_session)):
    field = await session.get(ExtractedField, field_id)
    if field is None:
        raise HTTPException(404, "Không tìm thấy trường dữ liệu")
    doc = await session.get(Document, field.document_id)
    if doc is None or doc.shipment_id != shipment_id:
        raise HTTPException(400, "Trường dữ liệu không thuộc shipment này")
    old = field.review_status
    field.review_status = "CONFIRMED"
    session.add(FieldValueHistory(field_id=field.id, old_value=field.normalized_value, new_value=field.normalized_value, reason="Xác nhận giá trị"))
    record_audit(session, "field", field.id, "FIELD_CONFIRMED", payload={"field_key": field.field_key, "from": old})
    await refresh_shipment_status(session, shipment_id)
    await session.commit()
    return serialize_field(field)


@router.get("/shipments/{shipment_id}/fields/{field_id}/history")
async def field_history(shipment_id: int, field_id: int, session: AsyncSession = Depends(get_session)):
    rows = (
        await session.execute(
            select(FieldValueHistory).where(FieldValueHistory.field_id == field_id).order_by(FieldValueHistory.created_at.desc())
        )
    ).scalars().all()
    return [
        {
            "id": r.id,
            "old_value": r.old_value,
            "new_value": r.new_value,
            "actor": r.actor,
            "reason": r.reason,
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.get("/shipments/{shipment_id}/parties")
async def get_parties(shipment_id: int, session: AsyncSession = Depends(get_session)):
    parties = (await session.execute(select(Party).where(Party.shipment_id == shipment_id))).scalars().all()
    out = []
    for party in parties:
        links = (await session.execute(select(DocumentParty).where(DocumentParty.party_id == party.id))).scalars().all()
        docs = []
        for link in links:
            doc = await session.get(Document, link.document_id)
            docs.append({"document_id": link.document_id, "filename": doc.filename if doc else None, "role": link.role})
        out.append(
            {
                "id": party.id,
                "raw_name": party.raw_name,
                "canonical_name": party.canonical_name,
                "roles": sorted({d["role"] for d in docs}),
                "documents": docs,
            }
        )
    return out
