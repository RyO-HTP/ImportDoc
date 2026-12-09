from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pymupdf

from ..models import DocumentSection, ExtractedField


HEADINGS = {
    "SALES_CONTRACT_PO": ("PURCHASE CONTRACT", "SALES CONTRACT", "SALE CONTRACT", "CONTRACT", "PURCHASE ORDER",
                          "HỢP ĐỒNG MUA BÁN", "HỢP ĐỒNG NGOẠI THƯƠNG", "ĐƠN ĐẶT HÀNG"),
    "COMMERCIAL_INVOICE": ("COMMERCIAL INVOICE", "INVOICE", "HÓA ĐƠN THƯƠNG MẠI"),
    "PACKING_LIST": ("PACKING LIST", "PACKING SLIP", "PHIẾU ĐÓNG GÓI", "BẢNG KÊ ĐÓNG GÓI"),
    "TRANSPORT_DOCUMENT": ("BILL OF LADING", "OCEAN BILL OF LADING", "SEA WAYBILL", "VẬN ĐƠN ĐƯỜNG BIỂN"),
    "AIR_WAYBILL": ("AIR WAYBILL", "AIR CONSIGNMENT NOTE", "VẬN ĐƠN HÀNG KHÔNG"),
    "ARRIVAL_NOTICE": ("ARRIVAL NOTICE", "CARGO ARRIVAL NOTICE", "NOTICE OF ARRIVAL",
                       "GIẤY BÁO HÀNG ĐẾN", "THÔNG BÁO HÀNG ĐẾN"),
    "CARGO_MANIFEST": ("CARGO MANIFEST", "VESSEL MANIFEST", "BẢN KHAI HÀNG HÓA"),
    "DELIVERY_ORDER": ("DELIVERY ORDER", "ELECTRONIC DELIVERY ORDER", "LỆNH GIAO HÀNG"),
    "CERTIFICATE_OF_ORIGIN": ("CERTIFICATE OF ORIGIN", "GIẤY CHỨNG NHẬN XUẤT XỨ"),
    "PHYTOSANITARY_CERTIFICATE": ("PHYTOSANITARY CERTIFICATE", "GIẤY CHỨNG NHẬN KIỂM DỊCH THỰC VẬT"),
    "FUMIGATION_CERTIFICATE": ("FUMIGATION CERTIFICATE", "CERTIFICATE OF FUMIGATION", "GIẤY CHỨNG NHẬN HUN TRÙNG"),
}
UNCLASSIFIED = {"", "UNKNOWN", "MIXED_BUNDLE"}


def heading_from_text(text: str, doc_type: str) -> str | None:
    known = HEADINGS.get(doc_type, ())
    for line in text.splitlines()[:30]:
        if " ".join(line.upper().split()) in known:
            return line.strip()
    return None


@lru_cache(maxsize=16)
def _page_headings(path: Path, version: int) -> dict[int, str]:
    try:
        with pymupdf.open(path) as pdf:
            return {
                page.number + 1: page.get_text(
                    clip=pymupdf.Rect(page.rect.x0, page.rect.y0, page.rect.x1, page.rect.y0 + page.rect.height * 0.42),
                    sort=True,
                )
                for page in pdf
            }
    except (OSError, RuntimeError, ValueError):
        return {}


def stored_section_pages(section: DocumentSection) -> list[dict]:
    stored = {page["page"]: page for page in section.page_metadata or ()}
    return [
        {"title": None, **stored.get(number, {}), "page": number, "doc_type": section.section_type}
        for number in range(section.page_start + 1, section.page_end + 2)
    ]


def describe_sections(sections: list[DocumentSection], storage_path: str) -> tuple[list[dict], list[dict]]:
    descriptions, pages = [], []
    pdf_text = None
    for section in sections:
        first, last = section.page_start + 1, section.page_end + 1
        section_pages = stored_section_pages(section)
        title = next((page["title"] for page in section_pages if page["title"]), None)
        if title is None and section.section_type in HEADINGS:
            if pdf_text is None:
                path = Path(storage_path)
                try:
                    pdf_text = _page_headings(path, path.stat().st_mtime_ns) if path.suffix.lower() == ".pdf" else {}
                except OSError:
                    pdf_text = {}
            for page in section_pages:
                page["title"] = heading_from_text(pdf_text.get(page["page"], ""), section.section_type)
            title = next((page["title"] for page in section_pages if page["title"]), None)
        descriptions.append({
            "id": section.id, "doc_type": section.section_type, "title": title,
            "page_start": first, "page_end": last,
        })
        pages.extend(section_pages)
    return descriptions, pages


def section_for_field(sections: list[DocumentSection], field: ExtractedField) -> DocumentSection | None:
    candidates = sections
    if field.section_id is not None:
        candidates = [section for section in candidates if section.id == field.section_id]
    if field.page is not None:
        candidates = [section for section in candidates if section.page_start < field.page <= section.page_end + 1]
    if field.section_type and field.section_type not in UNCLASSIFIED:
        candidates = [section for section in candidates if section.section_type == field.section_type]
    return candidates[0] if len(candidates) == 1 else None
