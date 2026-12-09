from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from openpyxl import load_workbook

from app.config import LLMSettings, Settings
from app.main import create_app

def _settings(tmp_path: Path) -> Settings:
    return Settings(
        llm=LLMSettings(api_key="test", base_url="http://example.invalid/v1", text_model="sonya", vision_model="vision_sonya"),
        data_dir=tmp_path / "storage",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'api.db'}",
    )


@pytest.fixture()
async def ctx(tmp_path: Path):
    from app import deps as deps_module

    app = create_app(_settings(tmp_path))
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        async with app.router.lifespan_context(app):
            yield ac
    deps_module._state.clear()


async def _seed() -> dict[str, int]:
    from app.db import session_scope
    from app.models import Document, ExtractedField, Shipment

    async with session_scope() as session:
        shipment = Shipment(code="LS-API")
        session.add(shipment)
        await session.flush()
        ids: dict[str, int] = {"sid": shipment.id}
        for name, doc_type, value in (("pl", "PACKING_LIST", "26400"), ("bl", "TRANSPORT_DOCUMENT", "26040")):
            doc = Document(
                shipment_id=shipment.id, filename=f"{name}.pdf", file_ext=".pdf", storage_path=f"/tmp/{name}.pdf",
                checksum=name, doc_type=doc_type, status="EXTRACTED",
            )
            session.add(doc)
            await session.flush()
            session.add_all([
                ExtractedField(document_id=doc.id, field_key="transport.waybill_no",
                               raw_value="BL000111", normalized_value="BL000111", page=1, grounding_verified=True),
                ExtractedField(document_id=doc.id, field_key="transport.gross_weight_unit",
                               raw_value="KG", normalized_value="KG", page=1, grounding_verified=True),
                ExtractedField(document_id=doc.id, field_key="transport.volume_cbm",
                               raw_value="42.5", normalized_value="42.5", page=1, grounding_verified=True),
                ExtractedField(document_id=doc.id, field_key="transport.volume_unit",
                               raw_value="CBM", page=1, grounding_verified=True),
            ])
            field = ExtractedField(
                document_id=doc.id, field_key="transport.gross_weight_kg", raw_value=value, normalized_value=value,
                page=1, grounding_verified=True
            )
            session.add(field)
            await session.flush()
            ids[name] = field.id
    return ids


async def test_get_consistency_empty_shipment_returns_null_run(ctx):
    client = ctx
    sid = (await client.post("/api/v1/shipments", json={"code": "EMPTY"})).json()["id"]
    r = await client.get(f"/api/v1/shipments/{sid}/consistency")
    assert r.status_code == 200
    body = r.json()
    assert body["run"] is None and not body["stale"] and body["findings"] == []
    assert body["counts"] == {"error": 0, "warning": 0}
    assert body["matrix"]


async def test_run_then_dismiss(ctx):
    client = ctx
    ids = await _seed()
    body = (await client.post(f"/api/v1/shipments/{ids['sid']}/consistency/run")).json()
    assert body["counts"] == {"error": 1, "warning": 0}
    assert body["status_counts"]["MISMATCH"] == 1 and body["status_counts"]["MATCH"] > 0
    fid = body["findings"][0]["id"]
    r = await client.post(f"/api/v1/consistency-findings/{fid}/dismiss", json={"note": "đúng"})
    assert r.status_code == 200
    body = r.json()
    assert body["findings"][0]["dismissed"] is True
    assert body["findings"][0]["dismiss_note"] == "đúng"
    assert body["counts"]["error"] == 0
    assert (await client.get(f"/api/v1/shipments/{ids['sid']}/consistency")).json() == body


async def test_readiness_tracks_conditional_documents_and_exports_the_snapshot(ctx):
    from app.db import session_scope
    from app.models import Document, ExtractedField

    ids = await _seed()
    async with session_scope() as session:
        notice = Document(shipment_id=ids["sid"], filename="arrival.pdf", file_ext=".pdf", storage_path="/tmp/arrival.pdf",
                          checksum="arrival", doc_type="ARRIVAL_NOTICE", status="EXTRACTED")
        session.add(notice)
        await session.flush()
        session.add(ExtractedField(document_id=notice.id, field_key="transport.waybill_no", raw_value="BL000111",
                                   normalized_value="BL000111", page=1, grounding_verified=True))
    url = f"/api/v1/shipments/{ids['sid']}/consistency"
    report = (await ctx.post(f"{url}/run")).json()
    readiness = report["readiness"]
    entries = {row["key"]: row for row in readiness["criteria"]}
    assert not readiness["ready"] and readiness["check_current"]
    assert entries["document.invoice"]["status"] == "MISSING"
    assert entries["document.invoice"]["comparison"] == "Chưa tìm thấy chứng từ trong hồ sơ"
    bill = entries["document.bill"]
    assert bill["status"] == "VERIFY" and bill["comparison"] == "Đã đối chiếu · Khớp"
    assert bill["finding_ids"] and all(any(f["id"] == finding_id and f["field_key"] == "transport.waybill_no"
                                          and f["status"] == "MATCH" for f in report["findings"]) for finding_id in bill["finding_ids"])
    assert entries["document.origin"]["status"] == "NOT_APPLICABLE"
    assert entries["declaration.declaration_kind"]["status"] == "MISSING"
    assert entries["declaration.declaration_no"]["status"] == "CUSTOMS_AUTO"
    required = {"snapshot": readiness["snapshot"], "key": "document.license", "decision": "REQUIRE", "reason": "Tra cứu chính sách"}
    response = await ctx.put(f"{url}/readiness", json=required)
    assert response.status_code == 200
    license_row = next(row for row in response.json()["readiness"]["criteria"] if row["key"] == "document.license")
    assert license_row["required"] and license_row["status"] == "MISSING" and "Điểm d" in license_row["basis"]
    changed = await ctx.put(f"{url}/readiness", json={**required, "snapshot": "0" * 64})
    assert changed.status_code == 409
    invalid = await ctx.put(f"{url}/readiness", json={**required, "key": "declaration.declaration_kind",
                                                     "decision": "CONFIRM", "value": "không rõ"})
    assert invalid.status_code == 422
    valid = await ctx.put(f"{url}/readiness", json={**required, "key": "declaration.declaration_kind",
                                                   "decision": "CONFIRM", "value": "A11"})
    assert valid.status_code == 200
    entry = next(row for row in valid.json()["readiness"]["criteria"] if row["key"] == "declaration.declaration_kind")
    assert entry["value"] == "A11" and entry["status"] == "COMPLETE"
    assert not valid.json()["readiness"]["ready"]
    exported = await ctx.get(f"{url}/readiness.xlsx")
    assert exported.status_code == 200
    workbook = load_workbook(BytesIO(exported.content))
    assert workbook.active.title == "SAN_SANG_KHAI_BAO"
    assert workbook.active["A1"].value == "Chưa sẵn sàng khai báo"
    assert "KIEM_TRA_CHEO" in workbook.sheetnames


async def test_edited_field_invalidates_cached_run(ctx):
    client = ctx
    ids = await _seed()
    url = f"/api/v1/shipments/{ids['sid']}/consistency"
    run_id = (await client.post(f"{url}/run")).json()["run"]["id"]
    assert (await client.post(f"{url}/run")).json()["run"]["id"] == run_id
    r = await client.patch(f"/api/v1/shipments/{ids['sid']}/fields/{ids['pl']}", json={"value": "26401"})
    assert r.status_code == 200
    assert (await client.get(url)).json()["stale"]
    assert (await client.post(f"{url}/run")).json()["run"]["id"] != run_id


async def test_bundle_titles_and_fields_follow_their_document_sections(ctx, tmp_path):
    import pymupdf

    from app.db import session_scope
    from app.models import Document, DocumentSection, ExtractedField, Shipment

    path = tmp_path / "bundle.pdf"
    with pymupdf.open() as pdf:
        for heading in ("PURCHASE CONTRACT", "Tax Invoice", "PACKING LIST", "", ""):
            pdf.new_page().insert_text((100, 100), heading)
        pdf.save(path)

    async with session_scope() as session:
        shipment = Shipment(code="BUNDLE-TITLES")
        session.add(shipment)
        await session.flush()
        doc = Document(
            shipment_id=shipment.id, filename=path.name, file_ext=".pdf", storage_path=str(path),
            checksum="bundle-titles", page_count=5, doc_type="PACKING_LIST", status="EXTRACTED",
        )
        session.add(doc)
        await session.flush()
        contract = DocumentSection(document_id=doc.id, page_start=0, page_end=0, section_type="SALES_CONTRACT_PO")
        invoice = DocumentSection(document_id=doc.id, page_start=1, page_end=1, section_type="COMMERCIAL_INVOICE",
                                  page_metadata=[{"page": 2, "title": "Tax Invoice"}])
        packing = DocumentSection(document_id=doc.id, page_start=2, page_end=3, section_type="PACKING_LIST")
        unknown = DocumentSection(document_id=doc.id, page_start=4, page_end=4, section_type="UNKNOWN")
        session.add_all([contract, invoice, packing, unknown])
        await session.flush()
        session.add_all([
            ExtractedField(document_id=doc.id, section_id=contract.id, page=1, field_key="document.doc_number",
                           raw_value="CT-001", grounding_verified=True),
            ExtractedField(document_id=doc.id, section_id=invoice.id, page=2, field_key="document.doc_number",
                           raw_value="INV-001", grounding_verified=True),
            ExtractedField(document_id=doc.id, page=4, field_key="reference.invoice_no",
                           raw_value="INV-001", grounding_verified=True),
            ExtractedField(document_id=doc.id, section_id=packing.id, page=5, field_key="reference.invoice_no",
                           raw_value="OTHER-001", grounding_verified=True),
        ])
        base = f"/api/v1/shipments/{shipment.id}"

    payload = (await ctx.get(f"{base}/extractions")).json()["documents"][0]
    assert [(s["title"], s["page_start"], s["page_end"]) for s in payload["sections"]] == [
        ("PURCHASE CONTRACT", 1, 1), ("Tax Invoice", 2, 2), ("PACKING LIST", 3, 4), (None, 5, 5),
    ]
    assert payload["document"]["pages"][0]["title"] == "PURCHASE CONTRACT"
    assert next(f for f in payload["fields"] if f["page"] == 4)["section_id"] == payload["sections"][2]["id"]
    assert next(f for f in payload["fields"] if f["page"] == 5)["section_id"] is None

    result = (await ctx.post(f"{base}/consistency/run")).json()
    match, = [f for f in result["findings"] if f["field_key"] == "invoice.identity" and f["scope"] == "WITHIN_FILE"]
    assert match["status"] == "MATCH"
    assert [(source["title"], source["page_end"]) for source in match["sources"]] == [("Tax Invoice", 2), ("PACKING LIST", 4)]
    assert {value["raw_value"] for value in match["values"]} == {"INV-001"}
    link_review, = [finding for finding in result["findings"] if finding["field_key"] == "bundle.document_link"]
    assert link_review["status"] == "VERIFY" and link_review["severity"] == "INFO"
    assert [source["title"] for source in link_review["sources"]] == ["PURCHASE CONTRACT", "Tax Invoice", "PACKING LIST"]
    confirmed = (await ctx.put(
        f"{base}/consistency/bundles/{payload['document']['id']}", json={"same_lot": True},
    )).json()
    assert len(confirmed["groups"]) == 1
    assert len(confirmed["groups"][0]["documents"]) == 3
    assert not any(finding["field_key"] == "bundle.document_link" for finding in confirmed["findings"])
    assert any("Cùng lô theo xác nhận của người dùng" in link["signals"] for link in confirmed["groups"][0]["links"])


async def test_unknown_ids_return_404(ctx):
    client = ctx
    assert (await client.get("/api/v1/shipments/9999/consistency")).status_code == 404
    assert (await client.post("/api/v1/shipments/9999/consistency/run")).status_code == 404
    assert (await client.post("/api/v1/consistency-findings/9999/dismiss", json={})).status_code == 404
