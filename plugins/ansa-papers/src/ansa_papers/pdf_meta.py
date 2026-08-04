"""PDF metadata extraction.

Three-layer strategy, used by `import_pdf` to fill in missing flag values
and by `ansa paper extract` for dry-run inspection:

  1. Embedded XMP / Info dict (`pymupdf.Document.metadata`).
  2. First-page heuristics on the rendered text — largest font in the
     top half is the title; the next-largest text below it is the author
     line; "Abstract" / "©" / "Published" are anchored regex hits.
  3. DOI / arXiv regex over the front matter only — the text preceding the
     reference-list heading, or the first two pages when no heading is
     found. Identifiers in the bibliography belong to cited works; they are
     kept under `raw["reference_dois"]` for auditing but never adopted.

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
_ARXIV_RE = re.compile(
    r"\barXiv:\s*((?:\d{4}\.\d{4,5}(?:v\d+)?)|(?:[a-z\-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?))",
    re.IGNORECASE,
)
# Elsevier/Pergamon Publication Item Identifier. The DOI suffix for these
# journals is the lowercased PII (e.g. PII S0959-4388(99)80026-9 →
# 10.1016/s0959-4388(99)80026-9). PSCRIPT.DRV-era PDFs often carry only
# the PII in the XMP title; capturing it gives the resolver an
# authoritative DOI candidate.
_PII_RE = re.compile(
    r"\b(?:PII\s*:?\s*)?(S\d{4}-\d{3,4}\(\d{2}\)\d{5}-\d)\b",
    re.IGNORECASE,
)
_PII_TITLE_RE = re.compile(
    r"^\s*(?:PII\s*:?\s*)?S\d{4}-\d{3,4}\(\d{2}\)\d{5}-\d\s*$",
    re.IGNORECASE,
)
# A line that is nothing but a reference-list heading, optionally numbered
# ("6. References"). Anchored to a whole line so the word "references" inside
# running prose can't trip it.
_REFERENCES_HEADING_RE = re.compile(
    r"^[ \t]*(?:\d+[\.\)]?[ \t]*)?"
    r"(?:references?(?:\s+and\s+notes)?|bibliography"
    r"|literature\s+cited|works\s+cited)"
    r"[ \t]*:?[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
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
    # Candidates for downstream resolver — ordered by extraction confidence,
    # most likely first.
    title_candidates: list[str] = field(default_factory=list)
    doi_candidates: list[str] = field(default_factory=list)
    arxiv_candidates: list[str] = field(default_factory=list)
    first_page_text: str = ""

    def as_dict(self) -> dict:
        return {
            "title": self.title,
            "authors": list(self.authors),
            "year": self.year,
            "abstract": self.abstract,
            "doi": self.doi,
            "title_candidates": list(self.title_candidates),
            "doi_candidates": list(self.doi_candidates),
            "arxiv_candidates": list(self.arxiv_candidates),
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
        if info_title and not _looks_like_placeholder_title(info_title):
            out.title = info_title

        info_authors = _split_author_string(info.get("author") or "")
        if info_authors:
            out.authors = info_authors

        first_pages_text = _first_n_pages_text(doc, 2)
        full_text = _first_n_pages_text(doc, doc.page_count)
        out.first_page_text = first_pages_text[:2000]

        heur = _first_page_heuristics(doc)
        out.raw["heuristic"] = heur
        heur_candidates: list[str] = heur.get("title_candidates") or []
        if not out.title and heur.get("title") and not is_junk_title(heur["title"]):
            out.title = heur["title"]
        if not out.authors and heur.get("authors"):
            out.authors = heur["authors"]
        if not out.abstract and heur.get("abstract"):
            out.abstract = heur["abstract"]

        # Build title candidate set: XMP title (if usable) followed by
        # font-size-ranked first-page candidates. De-duplicated, original
        # order preserved.
        title_cands: list[str] = []
        if info_title and not _looks_like_placeholder_title(info_title):
            title_cands.append(info_title)
        for c in heur_candidates:
            if c and c not in title_cands:
                title_cands.append(c)
        out.title_candidates = [
            c for c in title_cands if 5 <= len(c) <= 400 and not is_junk_title(c)
        ]

        # DOI candidates: front matter only. A DOI printed in the reference
        # list belongs to a cited work, so adopting it silently attaches a
        # confidently-wrong identifier (which then poisons enrichment,
        # citekeys, and dedup). Preserve order of first occurrence; dedupe
        # lowercased.
        front_matter, references = _split_at_references(
            full_text, first_pages_text,
        )
        seen_dois: set[str] = set()
        for m in _DOI_RE.finditer(front_matter):
            d = m.group(0).rstrip(".,;)")
            key = d.lower()
            if key in seen_dois:
                continue
            seen_dois.add(key)
            out.doi_candidates.append(d)

        # Keep the discarded ones for auditability — when a paper ends up
        # with a wrong DOI we want to be able to see what was on offer.
        reference_dois: list[str] = []
        seen_ref: set[str] = set()
        for m in _DOI_RE.finditer(references):
            d = m.group(0).rstrip(".,;)")
            if d.lower() in seen_ref:
                continue
            seen_ref.add(d.lower())
            reference_dois.append(d)
        if reference_dois:
            out.raw["reference_dois"] = reference_dois
        # Elsevier/Pergamon PII reconstruction. Scan XMP title and the
        # first few KB of body text; reconstruct the DOI as
        # `10.1016/<pii.lower()>` and append to candidates if not already
        # present. The resolver's DOI branch is authoritative, so this
        # bypasses the title-search author guard for old Elsevier PDFs
        # whose XMP carries only the PII.
        for src in (info_title, full_text[:3000]):
            if not src:
                continue
            for m in _PII_RE.finditer(src):
                doi = f"10.1016/{m.group(1).lower()}"
                if doi.lower() in seen_dois:
                    continue
                seen_dois.add(doi.lower())
                out.doi_candidates.append(doi)

        if out.doi_candidates and not out.doi:
            out.doi = out.doi_candidates[0]

        # arXiv ids — same front-matter restriction and dedupe pattern.
        seen_arxiv: set[str] = set()
        for m in _ARXIV_RE.finditer(front_matter):
            a = m.group(1).strip()
            if a.lower() in seen_arxiv:
                continue
            seen_arxiv.add(a.lower())
            out.arxiv_candidates.append(a)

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


# Typesetting / distiller producer strings that leak into the XMP title on
# old PDFs. Substring match against the lowercased title.
_PRODUCER_TOKENS = (
    "dvips", "ghostscript", "acrobat distiller", "pscript", "quarkxpress",
    "pagemaker", "framemaker", "pdflatex",
)
_UNTITLED_RE = re.compile(r"^untitled\b|^untitled[\d\-_]", re.IGNORECASE)


def _split_at_references(full_text: str, first_pages_text: str) -> tuple[str, str]:
    """Split the document into (front matter, reference list).

    Identifiers scraped from the reference list belong to cited works, not to
    this paper. When no heading is found we can't tell where the bibliography
    starts, so we fall back to the first two pages — the conservative choice,
    since a missing DOI is recoverable and a wrong one is not.
    """
    m = _REFERENCES_HEADING_RE.search(full_text)
    if m:
        return full_text[:m.start()], full_text[m.start():]
    return first_pages_text, full_text[len(first_pages_text):]


def _looks_like_path(sl: str) -> bool:
    if sl.startswith("/") or sl.startswith("\\"):
        return True
    if re.match(r"[a-z]:\\", sl):  # Windows drive (C:\...)
        return True
    # No spaces but several path separators — a leaked file path, not a title.
    if " " not in sl and (sl.count("/") >= 2 or sl.count("\\") >= 2):
        return True
    return False


def is_junk_title(s: str) -> bool:
    """True when an extracted title is filesystem/producer/placeholder garbage.

    Catches the values old PDFs leak from XMP/Producer/embedded-path metadata
    (e.g. "Untitled-3", "/users/joe/src/tops/dvips", "dvips") so the importer
    never mints a citekey from them.
    """
    sl = (s or "").strip().lower()
    if not sl:
        return True
    if sl.endswith((".pdf", ".doc", ".docx")):
        return True
    if sl.startswith("microsoft word"):
        return True
    if _PII_TITLE_RE.match(s):
        return True
    if _UNTITLED_RE.match(sl):
        return True
    if _looks_like_path(sl):
        return True
    if any(tok in sl for tok in _PRODUCER_TOKENS):
        return True
    # A single all-lowercase alphabetic token is never a real article title.
    orig_words = (s or "").strip().split()
    if len(orig_words) == 1 and orig_words[0].isalpha() and orig_words[0].islower():
        return True
    return False


def _looks_like_placeholder_title(s: str) -> bool:
    return is_junk_title(s)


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
    lines: list[tuple[float, float, str]] = []  # (max_size, y, text)
    for block in page_dict.get("blocks", []):
        if block.get("type") != 0:  # 0 = text
            continue
        for line in block.get("lines", []):
            line_spans: list[tuple[float, float, str]] = []
            for span in line.get("spans", []):
                text = (span.get("text") or "").strip()
                if not text:
                    continue
                size = float(span.get("size") or 0)
                bbox = span.get("bbox") or [0, 0, 0, 0]
                item = (size, float(bbox[1]), text)
                spans.append(item)
                line_spans.append(item)
            if line_spans:
                y = min(s[1] for s in line_spans)
                size = max(s[0] for s in line_spans)
                text = re.sub(r"\s+", " ", " ".join(s[2] for s in line_spans)).strip()
                lines.append((size, y, text))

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

    # Build alternative title candidates by font-size group, descending.
    # Each group's spans are joined in reading order. The first group is
    # the same as `title` above; subsequent groups give the resolver
    # something to fall back to when the largest-font line is wrong
    # (running heads, journal banners, decorative pull-quotes).
    sizes = sorted({round(s[0], 1) for s in top_half}, reverse=True)
    title_candidates: list[str] = []
    for sz in sizes[:4]:
        group = [s for s in top_half if abs(s[0] - sz) < 0.5]
        group.sort(key=lambda s: s[1])
        cand = re.sub(r"\s+", " ", " ".join(s[2] for s in group)).strip()
        if 5 <= len(cand) <= 400 and cand not in title_candidates:
            title_candidates.append(cand)

    for cand in _old_style_multiline_title_candidates(lines, h):
        if cand not in title_candidates:
            title_candidates.append(cand)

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
    if title_candidates:
        out["title_candidates"] = title_candidates

    return out


def _old_style_multiline_title_candidates(
    lines: list[tuple[float, float, str]], page_height: float,
) -> list[str]:
    """Recover two-line article titles from journal-masthead first pages.

    Older scans often put the journal name in the largest font and the
    article title underneath in smaller all-caps lines. Font-size grouping
    alone sees only fragments, so join adjacent all-caps title-like lines.
    """
    out: list[str] = []
    top_lines = sorted(
        (l for l in lines if l[1] < page_height * 0.45),
        key=lambda l: l[1],
    )
    for i, (size, y, text) in enumerate(top_lines):
        if size < 10 or not _looks_like_all_caps_title_line(text):
            continue
        parts = [text]
        prev_y = y
        for next_size, next_y, next_text in top_lines[i + 1:i + 4]:
            if next_y - prev_y > 28:
                break
            if next_size < 9 or not _looks_like_all_caps_title_line(next_text):
                break
            parts.append(next_text)
            prev_y = next_y
        if len(parts) >= 2:
            cand = re.sub(r"\s+", " ", " ".join(parts)).strip()
            cand = re.sub(r"\s+[\d\*†‡§¶]+$", "", cand).strip()
            if 15 <= len(cand) <= 400 and cand not in out:
                out.append(cand)
    return out


def _looks_like_all_caps_title_line(text: str) -> bool:
    stripped = text.strip()
    skip_re = (
        r"\b(?:copyright|©|vol\.|no\.|december|january|february|march|april|"
        r"may|june|july|august|september|october|november)\b"
    )
    if not stripped or re.search(skip_re, stripped, re.IGNORECASE):
        return False
    letters = [ch for ch in stripped if ch.isalpha()]
    if len(letters) < 6:
        return False
    upper = sum(1 for ch in letters if ch.isupper())
    return upper / len(letters) >= 0.8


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
        if not _looks_like_name(p):
            continue
        out.append(p)
    if len(out) > 30:
        return []
    return out


# Common English function/sentence words that don't appear in real
# bylines. Surname particles ("von", "de", "van", "del", "der") and
# generational suffixes ("jr") are deliberately absent.
_SENTENCE_WORDS = frozenset({
    "the", "of", "is", "for", "with", "this", "that", "from", "they",
    "them", "are", "was", "were", "been", "to", "in", "on", "at", "by",
    "an", "as", "be", "or", "not", "but", "into", "over", "than", "then",
    "their", "we", "our", "us", "it", "its", "which", "where", "when",
    "have", "has", "had", "can", "could", "should", "would", "may",
    "might", "will", "about", "between", "such", "these", "those",
})


def _looks_like_name(s: str) -> bool:
    """Reject body-text fragments that the heuristic mis-identifies as authors.

    Real bylines are short (≤5 words), have at least one capitalized
    token, and don't contain English function words. PSCRIPT.DRV-era
    PDFs that put the byline at the same font size as the next text
    block leak fragments like "electrophysiological analysis of synaptic
    integration in principle" into the author slot — these poison the
    resolver's author-overlap guard, so we filter them at extraction.
    """
    words = s.split()
    if not words or len(words) > 5:
        return False
    if not any(w[:1].isupper() for w in words):
        return False
    return not any(w.lower() in _SENTENCE_WORDS for w in words)
