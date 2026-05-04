"""BibTeX import for the papers plugin.

Parses a .bib file and produces:
  - one `paper` node per entry (with title/year/doi/citekey/abstract/journal)
  - one `author` node per distinct author name (deduped within the import)
  - `authored_by` edges (paper -> author) with `position` property
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import bibtexparser

from ansa_core import Graph


@dataclass
class ImportSummary:
    papers_added: int = 0
    authors_added: int = 0
    edges_added: int = 0
    skipped: list[str] = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.skipped is None:
            self.skipped = []


def _split_authors(raw: str) -> list[str]:
    # bibtexparser v2 exposes the field as "Last, First and Last2, First2".
    parts = [p.strip() for p in raw.split(" and ")]
    return [p for p in parts if p]


def _existing_paper_by(g: Graph, *, citekey: str | None, doi: str | None):
    if doi:
        hits = g.query({"type": "paper", "where": {"doi": doi}, "limit": 1})
        if hits:
            return hits[0]
    if citekey:
        hits = g.query({"type": "paper", "where": {"citekey": citekey}, "limit": 1})
        if hits:
            return hits[0]
    return None


def _existing_author_by_name(author_cache: dict, g: Graph, name: str):
    if name in author_cache:
        return author_cache[name]
    hits = g.query({"type": "author", "where": {"name": name}, "limit": 1})
    if hits:
        author_cache[name] = hits[0]
        return hits[0]
    return None


def import_bibtex(g: Graph, path: str | Path, *, provenance: str = "bibtex-import") -> ImportSummary:
    text = Path(path).read_text(encoding="utf-8")
    library = bibtexparser.parse_string(text)
    summary = ImportSummary()
    author_cache: dict = {}

    for entry in library.entries:
        fields = {f.key: f.value for f in entry.fields}
        citekey = entry.key
        title = fields.get("title", "").strip("{}").strip()
        if not title:
            summary.skipped.append(f"{citekey}: missing title")
            continue

        doi = fields.get("doi") or None
        year_raw = fields.get("year")
        try:
            year = int(year_raw) if year_raw else None
        except ValueError:
            year = None

        if _existing_paper_by(g, citekey=citekey, doi=doi):
            summary.skipped.append(f"{citekey}: already present")
            continue

        properties = {
            "title": title,
            "citekey": citekey,
        }
        if year is not None:
            properties["year"] = year
        if doi:
            properties["doi"] = doi
        if abstract := fields.get("abstract"):
            properties["abstract"] = abstract
        if journal := (fields.get("journal") or fields.get("booktitle")):
            properties["journal"] = journal
        if arxiv_id := fields.get("eprint"):
            properties["arxiv_id"] = arxiv_id

        paper = g.add_node("paper", properties, provenance=provenance)
        summary.papers_added += 1

        author_names = _split_authors(fields.get("author", ""))
        for position, name in enumerate(author_names):
            author = _existing_author_by_name(author_cache, g, name)
            if author is None:
                author = g.add_node("author", {"name": name}, provenance=provenance)
                author_cache[name] = author
                summary.authors_added += 1
            g.add_edge(
                paper.id, author.id, "authored_by",
                {"position": position}, provenance=provenance,
            )
            summary.edges_added += 1

    return summary
