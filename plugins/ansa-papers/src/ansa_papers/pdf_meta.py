"""PDF metadata extraction.

Three-layer strategy, used by `import_pdf` to fill in missing flag values
and by `ansa paper extract` for dry-run inspection:

  1. Embedded XMP / Info dict (`pymupdf.Document.metadata`).
  2. First-page heuristics on the rendered text — largest font in the
     top half is the title; the next-largest text below it is the author
     line; "Abstract" / "©" / "Published" are anchored regex hits.
  3. DOI regex over the first two pages.

The caller is expected to merge results back into a paper's properties.
The raw extractor output (the PyMuPDF Info dict) is preserved so a
re-extraction pass doesn't have to re-read the bytes.

OCR fallback for image-only PDFs is *not* done here — `import_pdf`
runs OCR via the existing enricher when the extractor returns no
title and `ANSA_AUTO_OCR_FOR_METADATA` is enabled, then re-extracts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pymupdf


_DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(19[5-9]\d|20[0-4]\d)\b")
_COPYRIGHT_YEAR_RE = re.compile(
    r"(?:©|\(c\)|copyright|published)\D{0,40}((?:19|20)\d{2})",
    re.IGNORECASE,
)
_ABSTRACT_RE = re.compile(
    r"\bAbstract\b[\s\.\—\-:]*\n?(.{40,3000}?)"
    r"(?=\n\s*(?:Keywords?|1\.|1\s|I\.\s|Introduction)\b)",
    re.DOTALL | re.IGNORECASE,
)


@dataclass
class ExtractedMeta:
    title: str | None = None
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    abstract: str | None = None
    doi: str | None = None
    raw: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "title": self.title,
            "authors": list(self.authors),
            "year": self.year,
            "abstract": self.abstract,
            "doi": self.doi,
            "_raw": dict(self.raw),
        }


def extract(pdf_bytes: bytes) -> ExtractedMeta:
    """Best-effort metadata extraction. Never raises on malformed PDFs."""
    out = ExtractedMeta()
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as e:
        out.raw["error"] = f"open-failed:{type(e).__name__}:{e}"
        return out

    try:
        info = dict(doc.metadata or {})
        out.raw["info"] = info

        info_title = (info.get("title") or "").strip()
        if info_title and not _looks_like_filename(info_title):
            out.title = info_title

        info_authors = _split_author_string(info.get("author") or "")
        if info_authors:
            out.authors = info_authors

        first_pages_text = _first_n_pages_text(doc, 2)

        if not out.title or not out.authors:
            heur = _first_page_heuristics(doc)
            out.raw["heuristic"] = heur
            if not out.title and heur.get("title"):
                out.title = heur["title"]
            if not out.authors and heur.get("authors"):
                out.authors = heur["authors"]
            if not out.abstract and heur.get("abstract"):
                out.abstract = heur["abstract"]

        if not out.doi:
            m = _DOI_RE.search(first_pages_text)
            if m:
                out.doi = m.group(0).rstrip(".,;)")

        if not out.year:
            cm = _COPYRIGHT_YEAR_RE.search(first_pages_text)
            if cm:
                out.year = int(cm.group(1))
            else:
                ym = _YEAR_RE.search(first_pages_text)
                if ym:
                    out.year = int(ym.group(1))

        if not out.abstract:
            am = _ABSTRACT_RE.search(first_pages_text)
            if am:
                out.abstract = re.sub(r"\s+", " ", am.group(1)).strip()
    finally:
        doc.close()

    return out


def _looks_like_filename(s: str) -> bool:
    return s.lower().endswith((".pdf", ".doc", ".docx")) or s.startswith("Microsoft Word")


def _split_author_string(raw: str) -> list[str]:
    """Split a free-form XMP author field into individual names."""
    raw = raw.strip()
    if not raw:
        return []
    if ";" in raw:
        parts = [p.strip() for p in raw.split(";")]
    elif " and " in raw.lower():
        parts = re.split(r"\s+and\s+", raw, flags=re.IGNORECASE)
    elif raw.count(",") >= 2:
        # "Smith, J., Doe, J., Brown, T." style — pair commas
        tokens = [t.strip() for t in raw.split(",")]
        parts = []
        for i in range(0, len(tokens) - 1, 2):
            family, given = tokens[i], tokens[i + 1]
            if family and given:
                parts.append(f"{family}, {given}")
            elif family:
                parts.append(family)
        if len(tokens) % 2 == 1 and tokens[-1]:
            parts.append(tokens[-1])
    elif "," in raw:
        # Single "Family, Given" — keep as one
        parts = [raw]
    else:
        parts = [raw]
    return [p.strip() for p in parts if p.strip()]


def _first_n_pages_text(doc, n: int) -> str:
    chunks: list[str] = []
    for i in range(min(n, doc.page_count)):
        try:
            chunks.append(doc[i].get_text())
        except Exception:
            continue
    return "\n".join(chunks)


def _first_page_heuristics(doc) -> dict:
    if doc.page_count == 0:
        return {}
    page = doc[0]
    page_dict = page.get_text("dict")
    h = page.rect.height

    spans: list[tuple[float, float, str]] = []  # (size, y, text)
    for block in page_dict.get("blocks", []):
        if block.get("type") != 0:  # 0 = text
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = (span.get("text") or "").strip()
                if not text:
                    continue
                size = float(span.get("size") or 0)
                bbox = span.get("bbox") or [0, 0, 0, 0]
                spans.append((size, float(bbox[1]), text))

    if not spans:
        return {}

    top_half = [s for s in spans if s[1] < h * 0.5]
    if not top_half:
        return {}

    max_size = max(s[0] for s in top_half)

    # Title: spans within ~0.5pt of the largest font in the top half,
    # joined in reading order. Stop once we drop below the title size.
    title_spans = [s for s in top_half if s[0] >= max_size - 0.5]
    title_spans.sort(key=lambda s: s[1])
    title = re.sub(r"\s+", " ", " ".join(s[2] for s in title_spans)).strip()
    if len(title) < 5 or len(title) > 400:
        title = ""

    # Authors: text immediately below the title block, font smaller than title.
    title_y_max = max((s[1] for s in title_spans), default=0)
    author_window = (title_y_max + 1, title_y_max + 200)
    author_spans = [
        s for s in top_half
        if author_window[0] < s[1] < author_window[1] and s[0] < max_size - 0.5
    ]
    author_spans.sort(key=lambda s: s[1])
    author_text = " ".join(s[2] for s in author_spans)
    authors = _parse_author_line(author_text)

    out: dict = {}
    if title:
        out["title"] = title
    if authors:
        out["authors"] = authors

    return out


def _parse_author_line(line: str) -> list[str]:
    if not line:
        return []
    # Strip footnote/affiliation markers and trailing affiliation tokens.
    s = re.sub(r"[\d\*†‡§¶]+", "", line)
    s = re.sub(r"\s+", " ", s).strip(" ,;")
    # Cut at affiliation/contact keywords or email.
    for stop in ("Abstract", "ABSTRACT", "Department", "Universit", "Institute",
                 "Laboratory", "@", "http"):
        idx = s.find(stop)
        if idx > 0:
            s = s[:idx].strip(" ,;")
    if not s:
        return []
    parts = re.split(r",\s*|\s+and\s+|\s*&\s*", s)
    out = []
    for p in parts:
        p = p.strip(" ,;.")
        if not p or len(p) > 80:
            continue
        if " " not in p and len(p) <= 3:  # initials only / junk
            continue
        if not re.search(r"[A-Za-z]", p):
            continue
        out.append(p)
    if len(out) > 30:
        return []
    return out
