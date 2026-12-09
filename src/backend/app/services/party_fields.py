from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from .source_layout import PARTY_HEADINGS, page_words, party_field_boxes

_ADDRESS_KEYS = {"declaration.importer_address": "declaration.importer_name",
                 "declaration.exporter_address": "declaration.exporter_name"}
_REVIEWED = {"EDITED", "CONFIRMED"}


def _address_role(key: str) -> str | None:
    if key.startswith("party.") and key.endswith(".address"):
        return key.removesuffix(".address")
    return _ADDRESS_KEYS.get(key)


def _tokens(value: str) -> list[str]:
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold())


def _scope(field):
    return (field.page, getattr(field, "section_id", None), getattr(field, "section_start", None))


def _same_source(first, second, first_box, second_box) -> bool:
    if first.cell_ref or second.cell_ref:
        return first.cell_ref == second.cell_ref
    if not first_box or not second_box:
        return True
    return all(min(first_box[axis + 2], second_box[axis + 2]) - max(first_box[axis], second_box[axis])
               >= 0.7 * min(first_box[axis + 2] - first_box[axis], second_box[axis + 2] - second_box[axis])
               for axis in (0, 1))


def redundant_party_addresses(fields, located: dict[int, list[float]] | None = None) -> set[int]:
    """Suppress repeated reads of a role's address on the same source page."""
    located = located or {}
    groups = defaultdict(list)
    names = defaultdict(set)
    for field in fields:
        if not field.raw_value:
            continue
        if role := _address_role(field.field_key):
            groups[_scope(field), role].append(field)
        elif (field.field_key in _ADDRESS_KEYS.values()
              or field.field_key.startswith("party.") and field.field_key.count(".") == 1):
            names[_scope(field), field.field_key].add(tuple(_tokens(field.raw_value)))

    duplicates: set[int] = set()
    for key, group in groups.items():
        if len(group) < 2 or len(names[key]) > 1:
            continue
        variants = [(field, _tokens(field.raw_value), located.get(id(field)) or field.bbox) for field in group]
        variants.sort(key=lambda item: (item[0].review_status not in _REVIEWED, not (item[2] or item[0].cell_ref),
                                        not item[0].grounding_verified, len(item[1])))
        for index, (field, value, box) in enumerate(variants):
            if id(field) in duplicates or not value:
                continue
            for other, other_value, other_box in variants[index + 1:]:
                if other.review_status in _REVIEWED or not _same_source(field, other, box, other_box):
                    continue
                same_address = value == other_value
                if not same_address and box and len(value) >= 5 and value[0].isdigit():
                    prefix = other_value[:-len(value)]
                    same_address = (len(prefix) > 2 and prefix[0] in {"nvocc", "nvqcc"} and prefix[1] == "for"
                                    and other_value[-len(value):] == value)
                if same_address:
                    duplicates.add(id(other))
    return duplicates


def party_address_evidence(path: str | None, fields, *, locate_parties: bool = False) -> tuple[dict[int, list[float]], set[int]]:
    by_page = defaultdict(list)
    for field in fields:
        parts = field.field_key.split(".")
        if (field.page and field.raw_value and len(parts) > 1 and parts[0] == "party" and parts[1] in PARTY_HEADINGS
                and (locate_parties or _address_role(field.field_key))):
            by_page[field.page].append(field)

    located: dict[int, list[float]] = {}
    if path:
        for page, candidates in by_page.items():
            keys = [field.field_key for field in candidates]
            needs_location = any(not field.bbox for field in candidates)
            if needs_location and (locate_parties or len(set(keys)) < len(keys)):
                located.update(party_field_boxes(candidates, page_words(Path(path), page - 1)))
    return located, redundant_party_addresses(fields, located)
