"""Import paths for the papers plugin.

Four entry points, all backed by the same `Client` surface every other
plugin call uses:

  - `import_bibtex(path)`   — parse a .bib file, materialize papers + authors.
  - `import_doi(doi)`       — Crossref `/works/{doi}` lookup.
  - `import_arxiv(arxiv_id)`— arXiv API (Atom XML).
  - `import_pdf(path, ...)` — PUT a PDF into storage; build a paper node from
                              flag-supplied metadata.

Network calls go through an injected `httpx.Client` so tests can swap in a
`MockTransport`. Raw API responses are quarantined under `properties._raw`
so the schema-typed top-level fields remain clean.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import bibtexparser
import httpx

from ansa_cli.client import Client


CROSSREF_BASE = "https://api.crossref.org/works"
ARXIV_BASE = "https://export.arxiv.org/api/query"
DEFAULT_UA = "ansa-kg/0.x (mailto:ryan.ressmeyer@gmail.com)"


def _crossref_ua() -> str:
    import os
    return os.environ.get("ANSA_CROSSREF_UA", DEFAULT_UA)


# ---------- summary -----------------------------------------------------


@dataclass
class ImportSummary:
    papers_added: int = 0
    authors_added: int = 0
    edges_added: int = 0
    skipped: list[str] = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.skipped is None:
            self.skipped = []


# ---------- citekey utilities -------------------------------------------


def _ascii(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return "".join(ch for ch in s if ch.isalnum()).lower()


def _last_name(author: str) -> str:
    """Extract the family name from an author string in either form.

    `"Smith, Jane"` -> `"smith"`. `"Jane Smith"` -> `"smith"`.
    """
    a = author.strip()
    if "," in a:
        return _ascii(a.split(",", 1)[0])
    parts = a.split()
    return _ascii(parts[-1] if parts else a)


def make_citekey(*, first_author: str, year: int | None, title: str) -> str:
    last = _last_name(first_author) or "anon"
    title_word = ""
    for word in (title or "").split():
        title_word = _ascii(word)
        if title_word:
            break
    if not title_word:
        title_word = "paper"
    yr = str(year) if year else "nodate"
    return f"{last}{yr}{title_word}"


def _citekey_exists(client: Client, key: str) -> bool:
    return bool(client.query({"type": "paper", "where": {"citekey": key}, "limit": 1}))


def unique_citekey(client: Client, base: str, *, content_seed: str) -> str:
    if not _citekey_exists(client, base):
        return base
    digest = hashlib.sha256(content_seed.encode()).hexdigest()
    for n in range(0, len(digest) - 4):
        candidate = f"{base}{digest[n:n + 4]}"
        if not _citekey_exists(client, candidate):
            return candidate
    raise RuntimeError(f"could not find unique citekey for {base!r}")


# ---------- shared paper / author helpers --------------------------------


def _existing_paper_by(client: Client, *, citekey: str | None, doi: str | None):
    if doi:
        hits = client.query({"type": "paper", "where": {"doi": doi}, "limit": 1})
        if hits:
            return hits[0]
    if citekey:
        hits = client.query({"type": "paper", "where": {"citekey": citekey}, "limit": 1})
        if hits:
            return hits[0]
    return None


def _upsert_author(
    client: Client, name: str, *, cache: dict | None = None, provenance: str = "manual",
) -> tuple[dict, bool]:
    """Return (author, created)."""
    if cache is not None and name in cache:
        return cache[name], False
    hits = client.query({"type": "author", "where": {"name": name}, "limit": 1})
    if hits:
        author, created = hits[0], False
    else:
        author = client.add_node(
            type="author", properties={"name": name}, provenance=provenance,
        )
        created = True
    if cache is not None:
        cache[name] = author
    return author, created


def _attach_authors(
    client: Client,
    paper: dict,
    author_names: list[str],
    *,
    summary: ImportSummary,
    provenance: str,
    cache: dict | None = None,
) -> None:
    for position, name in enumerate(author_names):
        author, created = _upsert_author(
            client, name, cache=cache, provenance=provenance,
        )
        if created:
            summary.authors_added += 1
        client.add_edge(
            source=paper["id"], target=author["id"], type="authored_by",
            properties={"position": position}, provenance=provenance,
        )
        summary.edges_added += 1


# ---------- BibTeX -------------------------------------------------------


def _split_authors(raw: str) -> list[str]:
    parts = [p.strip() for p in raw.split(" and ")]
    return [p for p in parts if p]


def import_bibtex(
    client: Client,
    path: str | Path,
    *,
    provenance: str = "bibtex-import",
) -> ImportSummary:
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

        if _existing_paper_by(client, citekey=citekey, doi=doi):
            summary.skipped.append(f"{citekey}: already present")
            continue

        properties = {"title": title, "citekey": citekey}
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

        paper = client.add_node(type="paper", properties=properties, provenance=provenance)
        summary.papers_added += 1

        _attach_authors(
            client, paper, _split_authors(fields.get("author", "")),
            summary=summary, provenance=provenance, cache=author_cache,
        )

    return summary


# ---------- Crossref / DOI -----------------------------------------------


def _strip_jats(text: str | None) -> str | None:
    if not text:
        return None
    return re.sub(r"<[^>]+>", "", text).strip() or None


def _crossref_to_props(msg: dict) -> tuple[dict, list[str]]:
    title = (msg.get("title") or [""])[0].strip()
    doi = msg.get("DOI")
    issued = (msg.get("issued") or {}).get("date-parts") or [[]]
    year = issued[0][0] if issued and issued[0] else None
    journal = (msg.get("container-title") or [""])[0] or None
    abstract = _strip_jats(msg.get("abstract"))

    authors: list[str] = []
    for a in msg.get("author") or []:
        family = (a.get("family") or "").strip()
        given = (a.get("given") or "").strip()
        if family and given:
            authors.append(f"{family}, {given}")
        elif family or given:
            authors.append(family or given)

    props: dict = {"title": title}
    if doi:
        props["doi"] = doi
    if year is not None:
        props["year"] = year
    if journal:
        props["journal"] = journal
    if abstract:
        props["abstract"] = abstract
    return props, authors


def import_doi(
    client: Client,
    doi: str,
    *,
    http: httpx.Client | None = None,
    provenance: str = "crossref-import",
) -> ImportSummary:
    summary = ImportSummary()
    if existing := _existing_paper_by(client, citekey=None, doi=doi):
        summary.skipped.append(f"{doi}: already present (citekey={existing['properties'].get('citekey')})")
        return summary

    own_http = http is None
    http = http or httpx.Client(
        headers={"User-Agent": _crossref_ua()}, timeout=30, follow_redirects=True,
    )
    try:
        r = http.get(f"{CROSSREF_BASE}/{doi}")
        r.raise_for_status()
        msg = r.json()["message"]
    finally:
        if own_http:
            http.close()

    props, authors = _crossref_to_props(msg)
    if not props.get("title"):
        summary.skipped.append(f"{doi}: crossref returned no title")
        return summary

    first = authors[0] if authors else "anon"
    base = make_citekey(
        first_author=first, year=props.get("year"), title=props["title"],
    )
    citekey = unique_citekey(client, base, content_seed=doi)
    props["citekey"] = citekey
    props["_raw"] = {"crossref": msg}

    paper = client.add_node(type="paper", properties=props, provenance=provenance)
    summary.papers_added += 1
    _attach_authors(
        client, paper, authors,
        summary=summary, provenance=provenance, cache={},
    )
    return summary


# ---------- arXiv --------------------------------------------------------


_ATOM_NS = "{http://www.w3.org/2005/Atom}"
_ARXIV_NS = "{http://arxiv.org/schemas/atom}"


def normalize_arxiv_id(raw: str) -> str:
    """Strip `arXiv:` prefix and trailing version suffix.

    `2106.12345v2` -> `2106.12345`. `arXiv:cs.LG/0102001` -> `cs.LG/0102001`.
    Old-style ids pass through (no version suffix to strip in most cases).
    """
    s = raw.strip()
    if s.lower().startswith("arxiv:"):
        s = s[6:]
    s = re.sub(r"v\d+$", "", s)
    return s


def _arxiv_entry_to_props(entry: ET.Element) -> tuple[dict, list[str]]:
    title = (entry.findtext(f"{_ATOM_NS}title") or "").strip()
    summary = (entry.findtext(f"{_ATOM_NS}summary") or "").strip()
    published = entry.findtext(f"{_ATOM_NS}published") or ""
    year = int(published[:4]) if published[:4].isdigit() else None
    doi = entry.findtext(f"{_ARXIV_NS}doi") or None
    journal = entry.findtext(f"{_ARXIV_NS}journal_ref") or None

    id_url = entry.findtext(f"{_ATOM_NS}id") or ""
    raw_id = id_url.rsplit("/", 1)[-1] if id_url else ""
    arxiv_id = normalize_arxiv_id(raw_id)

    authors: list[str] = []
    for a in entry.findall(f"{_ATOM_NS}author"):
        name = (a.findtext(f"{_ATOM_NS}name") or "").strip()
        if not name:
            continue
        # Atom returns "Given Family"; flip to "Family, Given".
        parts = name.rsplit(" ", 1)
        if len(parts) == 2:
            authors.append(f"{parts[1]}, {parts[0]}")
        else:
            authors.append(name)

    props: dict = {"title": title}
    if arxiv_id:
        props["arxiv_id"] = arxiv_id
    if year is not None:
        props["year"] = year
    if doi:
        props["doi"] = doi
    if journal:
        props["journal"] = journal
    if summary:
        props["abstract"] = summary
    return props, authors


def import_arxiv(
    client: Client,
    arxiv_id: str,
    *,
    http: httpx.Client | None = None,
    provenance: str = "arxiv-import",
) -> ImportSummary:
    summary = ImportSummary()
    norm_id = normalize_arxiv_id(arxiv_id)
    hits = client.query({"type": "paper", "where": {"arxiv_id": norm_id}, "limit": 1})
    if hits:
        summary.skipped.append(f"{norm_id}: already present (citekey={hits[0]['properties'].get('citekey')})")
        return summary

    own_http = http is None
    http = http or httpx.Client(timeout=30, follow_redirects=True)
    try:
        r = http.get(ARXIV_BASE, params={"id_list": norm_id})
        r.raise_for_status()
        raw_xml = r.text
    finally:
        if own_http:
            http.close()

    root = ET.fromstring(raw_xml)
    entries = root.findall(f"{_ATOM_NS}entry")
    if not entries:
        summary.skipped.append(f"{norm_id}: no arXiv entry")
        return summary
    entry = entries[0]

    props, authors = _arxiv_entry_to_props(entry)
    if not props.get("title"):
        summary.skipped.append(f"{norm_id}: arXiv returned no title")
        return summary

    # Dedupe by DOI too (arXiv preprints with assigned DOIs).
    if (doi := props.get("doi")) and _existing_paper_by(client, citekey=None, doi=doi):
        summary.skipped.append(f"{norm_id}: already present by DOI {doi}")
        return summary

    first = authors[0] if authors else "anon"
    base = make_citekey(
        first_author=first, year=props.get("year"), title=props["title"],
    )
    citekey = unique_citekey(client, base, content_seed=norm_id)
    props["citekey"] = citekey
    props["_raw"] = {"arxiv": raw_xml}

    paper = client.add_node(type="paper", properties=props, provenance=provenance)
    summary.papers_added += 1
    _attach_authors(
        client, paper, authors,
        summary=summary, provenance=provenance, cache={},
    )
    return summary


# ---------- PDF drop -----------------------------------------------------


def import_pdf(
    client: Client,
    pdf_path: str | Path,
    *,
    title: str,
    authors: list[str],
    year: int | None = None,
    citekey: str | None = None,
    provenance: str = "pdf-drop",
) -> ImportSummary:
    summary = ImportSummary()
    pdf_path = Path(pdf_path)
    data = pdf_path.read_bytes()
    content_hash = hashlib.sha256(data).hexdigest()

    if citekey is None:
        first = authors[0] if authors else "anon"
        base = make_citekey(first_author=first, year=year, title=title)
        citekey = unique_citekey(client, base, content_seed=content_hash)

    if _existing_paper_by(client, citekey=citekey, doi=None):
        summary.skipped.append(f"{citekey}: already present")
        return summary

    rel_path = f"{citekey}.pdf"
    client.put_file(
        "papers", "pdfs", rel_path, data, content_type="application/pdf",
    )

    props: dict = {
        "title": title,
        "citekey": citekey,
        "pdf": {
            "kind": "file_ref",
            "path": f"papers/pdfs/{rel_path}",
            "content_hash": content_hash,
            "managed_by_plugin": "papers",
        },
    }
    if year is not None:
        props["year"] = year

    paper = client.add_node(type="paper", properties=props, provenance=provenance)
    summary.papers_added += 1
    _attach_authors(
        client, paper, authors,
        summary=summary, provenance=provenance, cache={},
    )
    return summary
