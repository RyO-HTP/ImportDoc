from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .consistency_groups import company, folded, words
from .normalize import normalize_country


PAYMENT_METHODS = tuple(
    (method, re.compile(rf"(?<!\w)(?:{aliases})(?!\w)"))
    for method, aliases in (
        ("T/T", r"T\s*[/.-]\s*T|TT|TELEGRAPHIC TRANSFER|WIRE TRANSFER|BANK TRANSFER|CHUYỂN KHOẢN"),
        ("TTR", r"TTR"),
        ("L/C", r"L\s*[/.-]\s*C|LC|LETTER OF CREDIT"),
        ("D/P", r"D\s*[/.-]\s*P|DP|DOCUMENTS AGAINST PAYMENT"),
        ("D/A", r"D\s*[/.-]\s*A|DA|DOCUMENTS AGAINST ACCEPTANCE"),
        ("COD", r"COD|CASH ON DELIVERY"),
        ("O/A", r"O\s*[/.-]\s*A|OA|OPEN ACCOUNT"),
        ("CAD", r"CAD|CASH AGAINST DOCUMENTS"),
    )
)


def payment_method_and_terms(value: str) -> tuple[str | None, str | None]:
    text = re.sub(r"^PAYMENT (?:METHOD|TERMS?)\s*:\s*", "", folded(value))
    found = [(method, match) for method, pattern in PAYMENT_METHODS for match in pattern.finditer(text)]
    methods = {method for method, _ in found}
    if len(methods) != 1:
        return None, None
    for _, match in sorted(found, key=lambda item: item[1].start(), reverse=True):
        text = text[:match.start()] + " " + text[match.end():]
    return next(iter(methods)), payment_terms_text(text)


def payment_terms_text(value: str) -> str | None:
    text = folded(value).strip(" :;.,()-")
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\bAGAINST (?:A )?COP(?:Y|IES) OF (?:THE )?DOCUMENTS\b", "AGAINST COPY OF DOCUMENTS", text)
    return text if re.search(r"\w", text) else None


@dataclass(frozen=True)
class Address:
    base: str
    postal_code: str | None = None

    def __str__(self) -> str:
        return f"{self.base} · {self.postal_code}" if self.postal_code else self.base


def address(value: str) -> Address:
    text = words(value)
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).replace("Đ", "D")
    text = re.sub(r"\b(?:HO ?CHI ?MINH CITY|HCMC)\b", "HO CHI MINH CITY", text)
    text = re.sub(r"\bVIET ?NAM$", "VIET NAM", text)
    postal = re.search(r"(?<=HO CHI MINH CITY )([0-9]{5,6}) (?=VIET NAM$)", text)
    if postal:
        return Address(text[:postal.start()] + text[postal.end():], postal[1])
    return Address(text)


def declaration_company_key(value: str) -> str:
    name = re.sub(r"\(([^()]+)\)", lambda m: "" if normalize_country(m[1]) else m[0], value)
    return company(name)


DECLARATION_ADDRESS_TERMS = (
    (r"\b(?:THUA DAT|LAND PLOT|LOT) (?:SO |NO )?", "LAND PLOT "),
    (r"\b(?:TO BAN DO|MAP SHEET|SHEET MAP) (?:SO |NO |NUMBER )?", "MAP SHEET "),
    (r"\bKHU PHO ([A-Z]+(?: [A-Z]+)*?)(?= (?:PHUONG|P|TP|THANH PHO|HO CHI MINH)\b|$)", r"\1 QUARTER"),
    (r"\bKHU PHO\b", "QUARTER"),
    (r"\b(?:PHUONG|P) ([A-Z0-9]+(?: [A-Z0-9]+)*?)(?= (?:TP |THANH PHO |HO CHI MINH|HCMC)|$)", r"\1 WARD"),
    (r"\b(?:TP|THANH PHO) HO CHI MINH(?: CITY)?\b", "HO CHI MINH CITY"),
    (r"\bVIET NAM\b", "VIETNAM"),
)


def declaration_address_key(value: str) -> str:
    normalized = address(value).base
    for pattern, replacement in DECLARATION_ADDRESS_TERMS:
        normalized = re.sub(pattern, replacement, normalized)
    return " ".join(normalized.split())
