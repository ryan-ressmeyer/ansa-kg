"""Bounded metadata extraction for book PDFs."""

from __future__ import annotations

from dataclasses import dataclass, field
import re

import pymupdf

from ansa_books.isbn import normalize_isbn


_ISBN_LABEL_RE = re.compile(
    r"\bISBN(?:-1[03])?\s*:?[\s]*([0-9Xx][0-9Xx\s-]{8,20}[0-9Xx])"
)


@dataclass
class ExtractedBookMeta:
    isbn: str | None = None
    pdf_page_count: int | None = None
    front_matter_text: str = ""
    raw: dict = field(default_factory=dict)


def extract(pdf_bytes: bytes, *, max_pages: int = 8) -> ExtractedBookMeta:
    result = ExtractedBookMeta()
    try:
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as error:
        result.raw["error"] = f"open-failed:{type(error).__name__}:{error}"
        return result

    try:
        result.pdf_page_count = document.page_count
        result.raw["info"] = dict(document.metadata or {})
        pages = [
            document[index].get_text("text")
            for index in range(min(document.page_count, max_pages))
        ]
        result.front_matter_text = "\n\f\n".join(pages)
        for match in _ISBN_LABEL_RE.finditer(result.front_matter_text):
            candidate = match.group(1).strip().rstrip(".,;:")
            try:
                result.isbn = normalize_isbn(candidate).isbn_13
                break
            except ValueError:
                continue
    finally:
        document.close()
    return result
