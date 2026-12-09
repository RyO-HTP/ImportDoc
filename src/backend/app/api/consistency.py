from __future__ import annotations

from io import BytesIO
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from openpyxl import Workbook
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record_audit
from ..deps import get_session
from ..models import ConsistencyFinding, Document, Shipment
from ..services.consistency import consistency_report, dismiss_finding, run_consistency_check
from ..services.export_excel import add_consistency_sheet
from ..services.readiness import READINESS_ACTION, valid_value

router = APIRouter(tags=["consistency"])


class DismissBody(BaseModel):
    note: str | None = None


class BundleScope(BaseModel):
    same_lot: bool


class ReadinessReview(BaseModel):
    snapshot: str = Field(min_length=64, max_length=64)
    key: str = Field(min_length=1, max_length=128)
    decision: Literal["CONFIRM", "REQUIRE", "NOT_APPLICABLE", "REOPEN"]
    value: str | None = Field(default=None, max_length=3000)
    reason: str = Field(min_length=1, max_length=1000)


async def _require_shipment(session: AsyncSession, shipment_id: int) -> None:
    if await session.get(Shipment, shipment_id) is None:
        raise HTTPException(404, "Không tìm thấy lô hàng")


@router.get("/shipments/{shipment_id}/consistency")
async def get_consistency(shipment_id: int, session: AsyncSession = Depends(get_session)) -> dict:
    await _require_shipment(session, shipment_id)
    return await consistency_report(session, shipment_id)


@router.post("/shipments/{shipment_id}/consistency/run")
async def run_consistency(
    shipment_id: int, session: AsyncSession = Depends(get_session)
) -> dict:
    await _require_shipment(session, shipment_id)
    await run_consistency_check(session, None, shipment_id)
    return await consistency_report(session, shipment_id)


@router.get("/shipments/{shipment_id}/consistency/readiness.xlsx")
async def download_readiness(shipment_id: int, session: AsyncSession = Depends(get_session)) -> Response:
    await _require_shipment(session, shipment_id)
    report = await consistency_report(session, shipment_id)
    workbook = Workbook()
    workbook.remove(workbook.active)
    add_consistency_sheet(workbook, report)
    workbook.active = 1
    output = BytesIO()
    workbook.save(output)
    return Response(output.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="san-sang-khai-bao-{shipment_id}.xlsx"'})


@router.put("/shipments/{shipment_id}/consistency/readiness")
async def review_readiness(
    shipment_id: int, body: ReadinessReview, session: AsyncSession = Depends(get_session),
) -> dict:
    await _require_shipment(session, shipment_id)
    report = await consistency_report(session, shipment_id)
    readiness = report["readiness"]
    if body.snapshot != readiness["snapshot"]:
        raise HTTPException(409, "Nguồn chứng từ đã thay đổi. Tải lại kết quả trước khi xác nhận.")
    row = next((item for item in readiness["criteria"] if item["key"] == body.key), None)
    if row is None or not row["editable"] or not body.reason.strip():
        raise HTTPException(422, "Chỉ tiêu hoặc căn cứ xác nhận không hợp lệ.")
    if body.decision in {"REQUIRE", "NOT_APPLICABLE"} and not row["document"]:
        raise HTTPException(422, "Lựa chọn này chỉ áp dụng cho chứng từ trong hồ sơ.")
    if body.decision == "CONFIRM" and not readiness["check_current"]:
        raise HTTPException(409, "Chạy lại kiểm tra chéo trước khi xác nhận chỉ tiêu.")
    value = (body.value or row["value"] or "").strip()
    if body.decision == "CONFIRM" and not (
        (value and valid_value(value, row["shape"])) or (row["document"] and row["document_sources"])
    ):
        raise HTTPException(422, "Hãy nhập giá trị đúng định dạng hoặc số chứng từ đã tra cứu.")
    record_audit(session, "shipment", shipment_id, READINESS_ACTION, payload={
        "key": body.key, "snapshot": body.snapshot, "decision": body.decision,
        "value": value if body.decision == "CONFIRM" else None, "reason": body.reason.strip(),
    })
    await session.commit()
    return await consistency_report(session, shipment_id)


@router.put("/shipments/{shipment_id}/consistency/bundles/{document_id}")
async def set_bundle_scope(
    shipment_id: int, document_id: int, body: BundleScope, session: AsyncSession = Depends(get_session),
) -> dict:
    doc = await session.get(Document, document_id)
    if doc is None or doc.shipment_id != shipment_id:
        raise HTTPException(404, "Không tìm thấy file trong lô hàng")
    if bool(doc.same_lot_confirmed) != body.same_lot:
        doc.same_lot_confirmed = body.same_lot
        record_audit(session, "document", document_id, "BUNDLE_SCOPE_CONFIRMED", payload={"same_lot": body.same_lot})
    await run_consistency_check(session, None, shipment_id)
    return await consistency_report(session, shipment_id)


@router.post("/consistency-findings/{finding_id}/dismiss")
async def dismiss(finding_id: int, body: DismissBody, session: AsyncSession = Depends(get_session)) -> dict:
    finding = await session.get(ConsistencyFinding, finding_id)
    if finding is None:
        raise HTTPException(404, "Không tìm thấy cảnh báo")
    await dismiss_finding(session, finding, body.note)
    record_audit(session, "consistency_finding", finding_id, "DISMISSED", payload={"note": body.note})
    await session.commit()
    return await consistency_report(session, finding.shipment_id)
