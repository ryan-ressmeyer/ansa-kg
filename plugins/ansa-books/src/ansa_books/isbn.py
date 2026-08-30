"""ISBN normalization and check-digit validation."""

from __future__ import annotations

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class NormalizedIsbn:
    isbn_10: str | None
    isbn_13: str


def _isbn10_valid(value: str) -> bool:
    if not re.fullmatch(r"\d{9}[\dX]", value):
        return False
    digits = [10 if char == "X" else int(char) for char in value]
    return sum((10 - index) * digit for index, digit in enumerate(digits)) % 11 == 0


def _isbn13_valid(value: str) -> bool:
    if not re.fullmatch(r"\d{13}", value):
        return False
    total = sum(
        int(char) * (1 if index % 2 == 0 else 3)
        for index, char in enumerate(value[:12])
    )
    return (10 - total % 10) % 10 == int(value[-1])


def _to_isbn13(isbn_10: str) -> str:
    stem = "978" + isbn_10[:9]
    total = sum(
        int(char) * (1 if index % 2 == 0 else 3)
        for index, char in enumerate(stem)
    )
    return stem + str((10 - total % 10) % 10)


def _to_isbn10(isbn_13: str) -> str | None:
    if not isbn_13.startswith("978"):
        return None
    stem = isbn_13[3:12]
    total = sum((10 - index) * int(char) for index, char in enumerate(stem))
    check = (11 - total % 11) % 11
    if check == 10:
        suffix = "X"
    elif check == 11:
        suffix = "0"
    else:
        suffix = str(check)
    candidate = stem + suffix
    return candidate if _isbn10_valid(candidate) else None


def normalize_isbn(value: str) -> NormalizedIsbn:
    cleaned = re.sub(r"[\s-]+", "", value).upper()
    if len(cleaned) == 10 and _isbn10_valid(cleaned):
        return NormalizedIsbn(isbn_10=cleaned, isbn_13=_to_isbn13(cleaned))
    if len(cleaned) == 13 and _isbn13_valid(cleaned):
        return NormalizedIsbn(isbn_10=_to_isbn10(cleaned), isbn_13=cleaned)
    raise ValueError(f"invalid ISBN: {value!r}")
