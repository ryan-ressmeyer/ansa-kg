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
import os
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
def _default_ua() -> str:
    """Contact User-Agent for polite API access. Set ANSA_CONTACT_EMAIL to
    embed a `mailto:`; otherwise fall back to the project URL."""
    email = os.environ.get("ANSA_CONTACT_EMAIL", "").strip()
    contact = f"mailto:{email}" if email else "+https://github.com/ryan-ressmeyer/ansa-kg"
    return f"ansa-kg/0.x ({contact})"


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _maybe_auto_enrich(client: Client, paper_id: str, *, has_pdf: bool) -> None:
    """Synchronous auto-OCR + auto-embed gated by env flags.

    Both default ON; both soft-fail if the underlying tool is missing.
    """
    if has_pdf and _env_flag("ANSA_AUTO_OCR", True):
        try:
            from ansa_papers.enrichers import run_ocr

            run_ocr(client, paper_id)
        except Exception:
            # Status is recorded inside run_ocr on the paper itself; we
            # never want a tooling miss to break the import.
            pass

    if _env_flag("ANSA_AUTO_EMBED", True):
        try:
            from ansa_papers.enrichers import run_embed

            run_embed(client, paper_id)
        except Exception:
            pass


def _maybe_auto_cites(client: Client, paper_id: str) -> None:
    """Synchronous citation extraction + reconciliation gated by env flag.

    Best-effort: failures (e.g. malformed `_raw.crossref`) log via the
    candidate-node mechanism but never break an import. Always runs the
    reconciliation pass so a newly-landed paper resolves prior dangling
    references even when extraction itself yields nothing.
    """
    if not _env_flag("ANSA_AUTO_CITES", True):
        return
    try:
        from ansa_papers.citations import (
            materialize_cites,
            reconcile_candidates_for_paper,
        )

        materialize_cites(client, paper_id)
        reconcile_candidates_for_paper(client, paper_id)
    except Exception:
        pass


def _crossref_ua() -> str:
    return os.environ.get("ANSA_CROSSREF_UA", _default_ua())


# ---------- summary -----------------------------------------------------


@dataclass
class ImportSummary:
    papers_added: int = 0
    authors_added: int = 0
    edges_added: int = 0
    skipped: list[str] = None  # type: ignore[assignment]
    paper_ids: list[str] = None  # type: ignore[assignment]
    pdf_fetch: dict | None = None
    warnings: list[str] = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.skipped is None:
            self.skipped = []
        if self.paper_ids is None:
            self.paper_ids = []
        if self.warnings is None:
            self.warnings = []


def _maybe_fetch_pdf(
    client: Client, paper_id: str, *, enabled: bool | None,
) -> dict | None:
    """Run pdf_fetch.fetch_pdf when enabled. Soft-fails — returns None on error."""
    if enabled is False:
        return None
    if enabled is None and not _env_flag("ANSA_PDF_FETCH", True):
        return None
    try:
        from ansa_papers import pdf_fetch as _pf
        result = _pf.fetch_pdf(client, paper_id)
        return result.as_dict()
    except Exception as e:
        return {"status": f"failed:{type(e).__name__}", "error": str(e)}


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


# Leading words that carry no descriptive weight in a citekey. Articles plus
# common short prepositions/conjunctions — skipped so e.g. "The Visual Cortex"
# keys on "visual", not "the". A title made entirely of these falls back to its
# first word (see make_citekey).
_CITEKEY_STOPWORDS = frozenset({
    "a", "an", "the",
    "on", "of", "in", "to", "for", "with", "at", "by", "from", "as",
    "into", "onto", "upon", "via",
    "and", "or", "but", "nor",
})


def make_citekey(*, first_author: str, year: int | None, title: str) -> str:
    last = _last_name(first_author) or "anon"
    words = [w for w in (_ascii(w) for w in (title or "").split()) if w]
    # First content word (skipping stopwords); fall back to the first word so a
    # degenerate all-stopword title still yields something over "paper".
    title_word = next(
        (w for w in words if w not in _CITEKEY_STOPWORDS),
        words[0] if words else "paper",
    )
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

        properties = {"title": title, "citekey": citekey, "metadata_source": "bibtex"}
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
        summary.paper_ids.append(paper["id"])

        _attach_authors(
            client, paper, _split_authors(fields.get("author", "")),
            summary=summary, provenance=provenance, cache=author_cache,
        )
        # bibtex import: only attempt fetch when we have something resolvable.
        if doi or fields.get("eprint"):
            pdf_result = _maybe_fetch_pdf(client, paper["id"], enabled=None)
        else:
            pdf_result = None
        has_pdf = bool(pdf_result and pdf_result.get("status") == "fetched")
        _maybe_auto_enrich(client, paper["id"], has_pdf=has_pdf)
        _maybe_auto_cites(client, paper["id"])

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
    fetch_pdf: bool | None = None,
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
    props["metadata_source"] = "crossref-doi"
    props["_raw"] = {"crossref": msg}

    paper = client.add_node(type="paper", properties=props, provenance=provenance)
    summary.papers_added += 1
    summary.paper_ids.append(paper["id"])
    _attach_authors(
        client, paper, authors,
        summary=summary, provenance=provenance, cache={},
    )
    pdf_result = _maybe_fetch_pdf(client, paper["id"], enabled=fetch_pdf)
    summary.pdf_fetch = pdf_result
    has_pdf = bool(pdf_result and pdf_result.get("status") == "fetched")
    _maybe_auto_enrich(client, paper["id"], has_pdf=has_pdf)
    _maybe_auto_cites(client, paper["id"])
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
    fetch_pdf: bool | None = None,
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
    props["metadata_source"] = "arxiv-api"
    props["_raw"] = {"arxiv": raw_xml}

    paper = client.add_node(type="paper", properties=props, provenance=provenance)
    summary.papers_added += 1
    summary.paper_ids.append(paper["id"])
    _attach_authors(
        client, paper, authors,
        summary=summary, provenance=provenance, cache={},
    )
    pdf_result = _maybe_fetch_pdf(client, paper["id"], enabled=fetch_pdf)
    summary.pdf_fetch = pdf_result
    has_pdf = bool(pdf_result and pdf_result.get("status") == "fetched")
    _maybe_auto_enrich(client, paper["id"], has_pdf=has_pdf)
    _maybe_auto_cites(client, paper["id"])
    return summary


# ---------- PDF drop -----------------------------------------------------


def _ocr_for_metadata(pdf_bytes: bytes) -> bytes | None:
    """Run ocrmypdf in-place on PDF bytes for metadata extraction.

    Returns OCR'd PDF bytes on success, None otherwise. Used by
    `import_pdf` when first-page extraction yields no usable title and
    `ANSA_AUTO_OCR_FOR_METADATA` is enabled.
    """
    import shutil as _sh
    import subprocess as _sp
    import tempfile as _tf

    bin_path = _sh.which("ocrmypdf")
    if bin_path is None:
        return None
    with _tf.TemporaryDirectory() as td:
        td_path = Path(td)
        in_pdf = td_path / "in.pdf"
        out_pdf = td_path / "out.pdf"
        in_pdf.write_bytes(pdf_bytes)
        cmd = [bin_path, "--quiet", "--skip-text", str(in_pdf), str(out_pdf)]
        try:
            proc = _sp.run(cmd, capture_output=True, text=True, timeout=600)
        except _sp.TimeoutExpired:
            return None
        if proc.returncode == 0 and out_pdf.exists():
            return out_pdf.read_bytes()
        # PDF/A render failure — retry as plain pdf.
        if proc.returncode == 7:
            retry = [bin_path, "--quiet", "--skip-text", "--output-type", "pdf",
                     str(in_pdf), str(out_pdf)]
            try:
                proc2 = _sp.run(retry, capture_output=True, text=True, timeout=600)
            except _sp.TimeoutExpired:
                return None
            if proc2.returncode == 0 and out_pdf.exists():
                return out_pdf.read_bytes()
        return None


def import_pdf(
    client: Client,
    pdf_path: str | Path,
    *,
    title: str | None = None,
    authors: list[str] | None = None,
    year: int | None = None,
    citekey: str | None = None,
    provenance: str = "pdf-drop",
    enrich_crossref: bool = True,
    http: httpx.Client | None = None,
) -> ImportSummary:
    """Import a PDF, extracting metadata when flags are absent.

    Flag values (`title`, `authors`, `year`) win silently when supplied —
    the extractor only fills gaps. If extraction still leaves us without
    a title, the file is recorded in `summary.skipped` rather than
    raising.
    """
    from ansa_papers import pdf_meta

    summary = ImportSummary()
    pdf_path = Path(pdf_path)
    data = pdf_path.read_bytes()
    content_hash = hashlib.sha256(data).hexdigest()

    extracted = pdf_meta.extract(data)

    # If extraction yielded no title at all and auto-OCR-for-metadata is
    # on, OCR the file and try once more. The cleaned bytes become the
    # canonical PDF stored on disk.
    if (
        not extracted.title
        and not extracted.title_candidates
        and _env_flag("ANSA_AUTO_OCR_FOR_METADATA", True)
    ):
        ocr_bytes = _ocr_for_metadata(data)
        if ocr_bytes:
            data = ocr_bytes
            content_hash = hashlib.sha256(data).hexdigest()
            extracted = pdf_meta.extract(data)

    # Authoritative resolution against Crossref / S2.
    from ansa_papers.metadata_resolver import ResolverCandidates, resolve as resolve_meta
    candidates = ResolverCandidates.from_extracted(extracted)
    resolved = None
    if enrich_crossref:
        try:
            resolved = resolve_meta(
                candidates, http=http, prior_authors=list(extracted.authors),
            )
        except Exception:
            resolved = None

    # Apply precedence:
    #   user flags > authoritative resolution > local extraction
    dropped_dois: list[str] = []
    if resolved:
        eff_title = title or resolved.title
        eff_authors = authors if authors else list(resolved.authors) or list(extracted.authors)
        eff_year = year if year is not None else (resolved.year if resolved.year is not None else extracted.year)
        eff_doi = resolved.doi
        eff_abstract = resolved.abstract or extracted.abstract
        eff_journal = resolved.journal
        metadata_source = resolved.source
        metadata_score = resolved.score
        doi_source = resolved.source if eff_doi else None
    else:
        eff_title = title or extracted.title or (extracted.title_candidates[0] if extracted.title_candidates else None)
        eff_authors = authors if authors else list(extracted.authors)
        eff_year = year if year is not None else extracted.year
        # A scraped DOI is only trustworthy when nothing has contradicted it.
        # If the resolver ran, it already fetched every DOI candidate from
        # Crossref and rejected each one for not matching this paper's title —
        # adopting one here would contradict the check that just ran, which is
        # how a bibliography DOI ends up attached to the wrong paper.
        eff_doi = None if enrich_crossref else extracted.doi
        if enrich_crossref and extracted.doi_candidates:
            dropped_dois = list(extracted.doi_candidates)
        eff_abstract = extracted.abstract
        eff_journal = None
        metadata_source = "pdf-extracted"
        # Title came from the PDF itself with no authoritative resolution —
        # flag it low-confidence (score 0.0) unless the user supplied the title.
        metadata_score = None if title else 0.0
        doi_source = "pdf-front-matter" if eff_doi else None

    if not eff_title:
        summary.skipped.append(f"{pdf_path}: could not extract title")
        return summary
    if not eff_authors:
        eff_authors = ["anon"]

    # Prefer DOI dedupe when we have one.
    if eff_doi and (existing := _existing_paper_by(client, citekey=None, doi=eff_doi)):
        summary.skipped.append(
            f"{pdf_path}: already present by DOI {eff_doi} "
            f"(citekey={existing['properties'].get('citekey')})"
        )
        return summary

    if citekey is None:
        first = eff_authors[0] if eff_authors else "anon"
        base = make_citekey(first_author=first, year=eff_year, title=eff_title)
        citekey = unique_citekey(client, base, content_seed=content_hash)

    if _existing_paper_by(client, citekey=citekey, doi=None):
        summary.skipped.append(f"{citekey}: already present")
        return summary

    rel_path = f"{citekey}.pdf"
    client.put_file(
        "papers", "pdfs", rel_path, data, content_type="application/pdf",
    )

    props: dict = {
        "title": eff_title,
        "citekey": citekey,
        "metadata_source": metadata_source,
        "pdf": {
            "kind": "file_ref",
            "path": f"papers/pdfs/{rel_path}",
            "content_hash": content_hash,
            "managed_by_plugin": "papers",
        },
    }
    if metadata_score is not None:
        props["metadata_score"] = metadata_score
    if eff_year is not None:
        props["year"] = eff_year
    if eff_doi:
        props["doi"] = eff_doi
    if doi_source:
        props["doi_source"] = doi_source
    if eff_abstract:
        props["abstract"] = eff_abstract
    if eff_journal:
        props["journal"] = eff_journal
    raw: dict = {"pdf_meta": extracted.as_dict()["_raw"]}
    if resolved:
        raw.update(resolved.raw)
    props["_raw"] = raw

    paper = client.add_node(type="paper", properties=props, provenance=provenance)
    summary.papers_added += 1
    summary.paper_ids.append(paper["id"])
    if dropped_dois:
        shown = ", ".join(dropped_dois[:3])
        summary.warnings.append(
            f"{citekey}: ignored {len(dropped_dois)} DOI(s) found in the PDF "
            f"that Crossref could not match to this title ({shown}); if one is "
            f"correct, set it with `ansa paper set-doi {paper['id']} <doi>`"
        )
    if metadata_source == "pdf-extracted" and not title:
        msg = (
            f"{citekey}: low-confidence metadata (extracted from PDF, not "
            f"authoritatively resolved) — verify title/authors"
        )
        msg += (
            f"; set the DOI with `ansa paper set-doi {eff_doi}` to enrich"
            if eff_doi else "; set a DOI with `ansa paper set-doi` to enrich"
        )
        summary.warnings.append(msg)
    _attach_authors(
        client, paper, eff_authors,
        summary=summary, provenance=provenance, cache={},
    )
    _maybe_auto_enrich(client, paper["id"], has_pdf=True)
    _maybe_auto_cites(client, paper["id"])
    return summary
