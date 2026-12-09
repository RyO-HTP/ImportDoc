from __future__ import annotations

import re

from .source_layout import Word, bounds, visual_rows


HS_FIELD = "transport.reported_hs_code"
HS_FIELDS = {HS_FIELD, "line.hs_code", "goods.hs_code"}
HS_TYPES = {"TRANSPORT_DOCUMENT", "ARRIVAL_NOTICE", "DELIVERY_ORDER", "CARGO_MANIFEST", "AIR_WAYBILL",
            "COMMERCIAL_INVOICE", "PACKING_LIST", "CERTIFICATE_OF_ORIGIN"}

# Require an explicit label. This keeps PINs, tax IDs and shipment numbers out.
_LABELED = re.compile(
    r"(?<!\w)(?:H\.?\s*S\.?\s*(?:CODE\b|NO\b\.?|(?=[:#]))|M[ÃA]\s+HS\b)"
    r"\s*[:#]?\s*(?P<code>\d+(?:\s*\.\s*\d+)*)(?![\w/-]|\.\d)",
    re.IGNORECASE,
)


def hs_digits(raw: str | None) -> str | None:
    raw = (raw or "").strip()
    if not re.fullmatch(r"[0-9]+(?:\s*\.\s*[0-9]+)*", raw):
        return None
    digits = re.sub(r"\D", "", raw)
    return digits if len(digits) in {6, 8, 10, 12} else None


def read_labeled_hs(words: tuple[Word, ...]) -> list[Word]:
    found = []
    for row in visual_rows(words):
        parts = []
        offset = 0
        for word in row:
            parts.append((offset, offset + len(word.text), word))
            offset += len(word.text) + 1
        text = " ".join(word.text for word in row)
        for match in _LABELED.finditer(text):
            raw = match["code"]
            if hs_digits(raw) is None:
                continue
            # Words in separate table columns can share a y coordinate.
            lo, hi = match.span()
            phrase = [word for start, end, word in parts if start < hi and end > lo]
            if any(right.box[0] - left.box[2] > .055 for left, right in zip(phrase, phrase[1:])):
                continue
            lo, hi = match.span("code")
            value = [word for start, end, word in parts if start < hi and end > lo]
            confidence = min((word.confidence for word in phrase if word.confidence is not None), default=None)
            found.append(Word(raw, tuple(bounds(value)), confidence))
    return found
