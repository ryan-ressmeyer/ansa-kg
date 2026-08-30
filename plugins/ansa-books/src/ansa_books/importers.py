"""Book import workflows."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
import re

import bibtexparser
import httpx

from ansa_cli.client import Client
from ansa_papers.importers import make_citekey

from ansa_books.isbn import NormalizedIsbn, normalize_isbn


OPENLIBRARY_BASE = "https://openlibrary.org"


@dataclass
class ImportSummary:
    books_added: int = 0
    authors_added: int = 0
    edges_added: int = 0
    skipped: list[str] = field(default_factory=list)
    book_ids: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _user_agent() -> str:
    email = os.environ.get("ANSA_CONTACT_EMAIL", "").strip()
    contact = f"mailto:{email}" if email else "+https://github.com/ryan-ressmeyer/ansa-kg"
    return f"ansa-kg/0.x ({contact})"


def _existing_by_isbn(client: Client, isbn: NormalizedIsbn) -> dict | None:
    for field_name, value in (("isbn_13", isbn.isbn_13), ("isbn_10", isbn.isbn_10)):
        if not value:
            continue
        hits = client.query(
            {"type": "book", "where": {field_name: value}, "limit": 1}
        )
        if hits:
            return hits[0]
    return None


def _citekey_exists(client: Client, citekey: str) -> bool:
    return any(
        client.query(
            {"type": node_type, "where": {"citekey": citekey}, "limit": 1}
        )
        for node_type in ("paper", "book")
    )


def _unique_citekey(client: Client, base: str, *, seed: str) -> str:
    if not _citekey_exists(client, base):
        return base
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    for start in range(len(digest) - 3):
        candidate = f"{base}{digest[start:start + 4]}"
        if not _citekey_exists(client, candidate):
            return candidate
    raise RuntimeError(f"could not find a unique citekey for {base!r}")


def _year(value: object) -> int | None:
    match = re.search(r"\b(1[0-9]{3}|20[0-9]{2})\b", str(value or ""))
    return int(match.group(1)) if match else None


def _description(value: object) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, dict):
        body = value.get("value")
        return body.strip() if isinstance(body, str) and body.strip() else None
    return None


def _edition_to_properties(
    edition: dict,
    normalized: NormalizedIsbn,
    *,
    author_names: list[str],
    client: Client,
) -> dict:
    title = str(edition.get("title") or "").strip()
    if not title:
        raise ValueError("Open Library edition is missing a title")
    year = _year(edition.get("publish_date"))
    first_author = author_names[0] if author_names else "anon"
    base_citekey = make_citekey(
        first_author=first_author,
        year=year,
        title=title,
    )

    props: dict = {
        "title": title,
        "isbn_13": normalized.isbn_13,
        "citekey": _unique_citekey(
            client, base_citekey, seed=normalized.isbn_13
        ),
        "metadata_source": "openlibrary-isbn",
        "metadata_score": 1.0,
        "_raw": {"openlibrary": edition},
    }
    if normalized.isbn_10:
        props["isbn_10"] = normalized.isbn_10
    optional = {
        "subtitle": edition.get("subtitle"),
        "edition": edition.get("edition_name"),
        "publication_date": edition.get("publish_date"),
        "publisher": (edition.get("publishers") or [None])[0],
        "publication_place": (edition.get("publish_places") or [None])[0],
        "series": (edition.get("series") or [None])[0],
        "page_count": edition.get("number_of_pages"),
        "openlibrary_edition": edition.get("key"),
        "openlibrary_work": ((edition.get("works") or [{}])[0]).get("key"),
        "description": _description(edition.get("description")),
        "subjects": edition.get("subjects"),
    }
    languages = edition.get("languages") or []
    if languages and isinstance(languages[0], dict):
        optional["language"] = str(languages[0].get("key") or "").rsplit("/", 1)[-1]
    if year is not None:
        optional["year"] = year
    props.update({key: value for key, value in optional.items() if value not in (None, "", [])})
    return props


def _author_names(http: httpx.Client, edition: dict) -> tuple[list[str], list[dict]]:
    names: list[str] = []
    raw_authors: list[dict] = []
    for author_ref in edition.get("authors") or []:
        key = author_ref.get("key") if isinstance(author_ref, dict) else None
        if not key:
            continue
        response = http.get(f"{OPENLIBRARY_BASE}{key}.json")
        response.raise_for_status()
        raw = response.json()
        raw_authors.append(raw)
        name = str(raw.get("name") or "").strip()
        if name:
            names.append(name)
    return names, raw_authors


def lookup_isbn(
    isbn: str,
    *,
    http: httpx.Client | None = None,
) -> dict:
    """Resolve edition metadata without writing graph or storage state."""
    normalized = normalize_isbn(isbn)
    own_http = http is None
    http = http or httpx.Client(
        headers={"User-Agent": _user_agent()}, timeout=30, follow_redirects=True
    )
    try:
        response = http.get(f"{OPENLIBRARY_BASE}/isbn/{normalized.isbn_13}.json")
        response.raise_for_status()
        edition = response.json()
        known_isbns = {
            re.sub(r"[\s-]", "", str(value)).upper()
            for field_name in ("isbn_10", "isbn_13")
            for value in edition.get(field_name) or []
        }
        requested = {normalized.isbn_13, normalized.isbn_10}
        if not known_isbns.intersection(value for value in requested if value):
            raise ValueError("Open Library returned an edition without the requested ISBN")
        authors, raw_authors = _author_names(http, edition)
    finally:
        if own_http:
            http.close()
    preview = {
        "title": edition.get("title"),
        "subtitle": edition.get("subtitle"),
        "authors": authors,
        "year": _year(edition.get("publish_date")),
        "publication_date": edition.get("publish_date"),
        "edition": edition.get("edition_name"),
        "publisher": (edition.get("publishers") or [None])[0],
        "publication_place": (edition.get("publish_places") or [None])[0],
        "page_count": edition.get("number_of_pages"),
        "isbn_10": normalized.isbn_10,
        "isbn_13": normalized.isbn_13,
        "language": (
            str((edition.get("languages") or [{}])[0].get("key") or "").rsplit("/", 1)[-1]
            or None
        ),
        "subjects": edition.get("subjects"),
        "description": _description(edition.get("description")),
        "openlibrary_edition": edition.get("key"),
        "openlibrary_work": ((edition.get("works") or [{}])[0]).get("key"),
        "_raw": {"openlibrary": edition, "openlibrary_authors": raw_authors},
    }
    return {key: value for key, value in preview.items() if value not in (None, "", [])}


def import_isbn(
    client: Client,
    isbn: str,
    *,
    http: httpx.Client | None = None,
    provenance: str = "openlibrary-import",
    fetch_cover: bool = True,
) -> ImportSummary:
    normalized = normalize_isbn(isbn)
    summary = ImportSummary()
    if _existing_by_isbn(client, normalized):
        summary.skipped.append(f"{normalized.isbn_13}: already present")
        return summary

    own_http = http is None
    http = http or httpx.Client(
        headers={"User-Agent": _user_agent()}, timeout=30, follow_redirects=True
    )
    try:
        response = http.get(f"{OPENLIBRARY_BASE}/isbn/{normalized.isbn_13}.json")
        response.raise_for_status()
        edition = response.json()
        known_isbns = {
            re.sub(r"[\s-]", "", str(value)).upper()
            for field_name in ("isbn_10", "isbn_13")
            for value in edition.get(field_name) or []
        }
        requested = {normalized.isbn_13}
        if normalized.isbn_10:
            requested.add(normalized.isbn_10)
        if not known_isbns.intersection(requested):
            raise ValueError("Open Library returned an edition without the requested ISBN")
        authors, raw_authors = _author_names(http, edition)
        cover_data: bytes | None = None
        cover_url: str | None = None
        covers = edition.get("covers") or []
        if fetch_cover and covers:
            cover_url = f"https://covers.openlibrary.org/b/id/{covers[0]}-L.jpg"
            try:
                cover_response = http.get(cover_url)
                cover_response.raise_for_status()
                cover_data = cover_response.content or None
            except httpx.HTTPError:
                summary.warnings.append("Open Library cover download failed")

        google_raw: dict | None = None
        google_volume: dict | None = None
        google_key = os.environ.get("ANSA_GOOGLE_BOOKS_API_KEY", "").strip()
        missing_google_fields = not edition.get("description") or not edition.get("subjects")
        if google_key and missing_google_fields:
            try:
                google_response = http.get(
                    "https://www.googleapis.com/books/v1/volumes",
                    params={"q": f"isbn:{normalized.isbn_13}", "key": google_key},
                )
                google_response.raise_for_status()
                google_raw = google_response.json()
                for item in google_raw.get("items") or []:
                    info = item.get("volumeInfo") or {}
                    identifiers = {
                        str(identifier.get("identifier") or "").replace("-", "")
                        for identifier in info.get("industryIdentifiers") or []
                    }
                    title_matches = str(info.get("title") or "").casefold() == str(
                        edition.get("title") or ""
                    ).casefold()
                    if normalized.isbn_13 in identifiers or title_matches:
                        google_volume = item
                        break
            except httpx.HTTPError:
                summary.warnings.append("Google Books metadata lookup failed")
    finally:
        if own_http:
            http.close()

    props = _edition_to_properties(
        edition, normalized, author_names=authors, client=client
    )
    if raw_authors:
        props["_raw"]["openlibrary_authors"] = raw_authors
    if google_raw is not None:
        props["_raw"]["google_books"] = google_raw
    if google_volume is not None:
        google_info = google_volume.get("volumeInfo") or {}
        props["google_books_id"] = google_volume.get("id")
        fallback_fields = {
            "subtitle": google_info.get("subtitle"),
            "publisher": google_info.get("publisher"),
            "publication_date": google_info.get("publishedDate"),
            "description": google_info.get("description"),
            "page_count": google_info.get("pageCount"),
            "subjects": google_info.get("categories"),
            "language": google_info.get("language"),
        }
        for field_name, value in fallback_fields.items():
            if props.get(field_name) in (None, "", []) and value not in (None, "", []):
                props[field_name] = value
        if props.get("year") is None:
            google_year = _year(google_info.get("publishedDate"))
            if google_year is not None:
                props["year"] = google_year
        if not authors:
            authors = [str(name) for name in google_info.get("authors") or [] if str(name).strip()]
    book = client.add_node(type="book", properties=props, provenance=provenance)
    summary.books_added = 1
    summary.book_ids.append(book["id"])

    for position, name in enumerate(authors):
        hits = client.query(
            {"type": "author", "where": {"name": name}, "limit": 1}
        )
        if hits:
            author = hits[0]
        else:
            author = client.add_node(
                type="author", properties={"name": name}, provenance=provenance
            )
            summary.authors_added += 1
        client.add_edge(
            source=book["id"],
            target=author["id"],
            type="contributed_by",
            properties={"position": position, "role": "author"},
            provenance=provenance,
        )
        summary.edges_added += 1

    if cover_data:
        citekey = props["citekey"]
        filename = f"{citekey}.jpg"
        client.put_file(
            "books", "covers", filename, cover_data, content_type="image/jpeg"
        )
        updated = client.get_node(book["id"])
        updated_props = dict(updated["properties"])
        updated_props["cover"] = {
            "kind": "file_ref",
            "path": f"books/covers/{filename}",
            "content_hash": hashlib.sha256(cover_data).hexdigest(),
            "managed_by_plugin": "books",
        }
        updated_props.setdefault("_raw", {})["cover_source_url"] = cover_url
        client.update_node(book["id"], properties=updated_props)
    return summary


def _env_flag(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _bounded_metadata_ocr(pdf_bytes: bytes) -> bytes:
    import shutil
    import subprocess
    import tempfile

    executable = shutil.which("ocrmypdf")
    if executable is None:
        raise RuntimeError("ocrmypdf is not installed")
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "source.pdf"
        output = Path(directory) / "front-matter.pdf"
        source.write_bytes(pdf_bytes)
        completed = subprocess.run(
            [
                executable,
                "--pages", "1-8",
                "--skip-text",
                "--output-type", "pdf",
                str(source), str(output),
            ],
            capture_output=True,
            text=True,
            timeout=900,
        )
        if completed.returncode != 0 or not output.exists():
            raise RuntimeError(completed.stderr.strip() or "front-matter OCR failed")
        return output.read_bytes()


def import_bibtex(
    client: Client,
    path: str | Path,
    *,
    provenance: str = "book-bibtex-import",
) -> ImportSummary:
    library = bibtexparser.parse_string(Path(path).read_text(encoding="utf-8"))
    summary = ImportSummary()
    for entry in library.entries:
        if str(entry.entry_type).lower() not in ("book", "inbook", "manual"):
            summary.skipped.append(f"{entry.key}: not a book entry")
            continue
        fields = {field.key: field.value for field in entry.fields}
        title = str(fields.get("title") or "").strip("{}").strip()
        if not title:
            summary.skipped.append(f"{entry.key}: missing title")
            continue
        normalized = None
        raw_isbn = fields.get("isbn")
        if raw_isbn:
            try:
                normalized = normalize_isbn(str(raw_isbn))
            except ValueError:
                summary.warnings.append(f"{entry.key}: ignored invalid ISBN {raw_isbn!r}")
        if normalized and _existing_by_isbn(client, normalized):
            summary.skipped.append(f"{entry.key}: already present")
            continue
        year = _year(fields.get("year"))
        author_names = [
            name.strip() for name in str(fields.get("author") or "").split(" and ")
            if name.strip()
        ]
        editor_names = [
            name.strip() for name in str(fields.get("editor") or "").split(" and ")
            if name.strip()
        ]
        base_citekey = str(entry.key)
        citekey = _unique_citekey(
            client,
            base_citekey,
            seed=(normalized.isbn_13 if normalized else f"{title}:{year}"),
        )
        props: dict = {
            "title": title,
            "citekey": citekey,
            "metadata_source": "bibtex",
            "_raw": {"bibtex": fields},
        }
        if year is not None:
            props["year"] = year
        for field_name in (
            "subtitle", "edition", "publisher", "series", "volume", "language"
        ):
            value = fields.get(field_name)
            if value:
                props[field_name] = str(value).strip("{}").strip()
        if normalized:
            props["isbn_13"] = normalized.isbn_13
            if normalized.isbn_10:
                props["isbn_10"] = normalized.isbn_10
        book = client.add_node(type="book", properties=props, provenance=provenance)
        summary.books_added += 1
        summary.book_ids.append(book["id"])
        contributors = [
            *((name, "author") for name in author_names),
            *((name, "editor") for name in editor_names),
        ]
        for position, (name, role) in enumerate(contributors):
            hits = client.query(
                {"type": "author", "where": {"name": name}, "limit": 1}
            )
            if hits:
                contributor = hits[0]
            else:
                contributor = client.add_node(
                    type="author", properties={"name": name}, provenance=provenance
                )
                summary.authors_added += 1
            client.add_edge(
                source=book["id"], target=contributor["id"],
                type="contributed_by",
                properties={"position": position, "role": role},
                provenance=provenance,
            )
            summary.edges_added += 1
    return summary


def _existing_by_pdf_hash(client: Client, content_hash: str) -> dict | None:
    for book in client.list_nodes(type="book"):
        pdf_ref = (book.get("properties") or {}).get("pdf") or {}
        if pdf_ref.get("content_hash") == content_hash:
            return book
    return None


def import_pdf(
    client: Client,
    pdf_path: str | Path,
    *,
    isbn: str | None = None,
    http: httpx.Client | None = None,
    provenance: str = "book-pdf-import",
    metadata_ocr_runner: Callable[[bytes], bytes] | None = None,
    fetch_cover: bool = True,
) -> ImportSummary:
    """Import a book scan while preserving the uploaded bytes unchanged."""
    from ansa_books import pdf_meta

    path = Path(pdf_path)
    pdf_bytes = path.read_bytes()
    content_hash = hashlib.sha256(pdf_bytes).hexdigest()
    summary = ImportSummary()
    if _existing_by_pdf_hash(client, content_hash):
        summary.skipped.append(f"{path}: PDF already present")
        return summary

    extracted = pdf_meta.extract(pdf_bytes)
    if (
        isbn is None
        and extracted.isbn is None
        and (
            metadata_ocr_runner is not None
            or (
                not extracted.front_matter_text.strip()
                and _env_flag("ANSA_AUTO_OCR_FOR_METADATA", True)
            )
        )
    ):
        try:
            ocr_front_matter = (metadata_ocr_runner or _bounded_metadata_ocr)(pdf_bytes)
            extracted = pdf_meta.extract(ocr_front_matter)
        except Exception as error:
            summary.warnings.append(
                f"front-matter OCR failed: {type(error).__name__}: {error}"
            )
    effective_isbn = isbn or extracted.isbn
    if not effective_isbn:
        summary.skipped.append(f"{path}: could not find an ISBN in the front matter")
        return summary

    summary = import_isbn(
        client,
        effective_isbn,
        http=http,
        provenance=provenance,
        fetch_cover=fetch_cover,
    )
    if not summary.book_ids:
        return summary

    book = client.get_node(summary.book_ids[0])
    props = dict(book["properties"])
    citekey = props["citekey"]
    relative_path = f"{citekey}.pdf"
    client.put_file(
        "books",
        "pdfs",
        relative_path,
        pdf_bytes,
        content_type="application/pdf",
    )
    props["pdf"] = {
        "kind": "file_ref",
        "path": f"books/pdfs/{relative_path}",
        "content_hash": content_hash,
        "managed_by_plugin": "books",
    }
    if extracted.pdf_page_count is not None:
        props["pdf_page_count"] = extracted.pdf_page_count
    props["text_status"] = "pending"
    raw = dict(props.get("_raw") or {})
    raw["pdf_meta"] = {
        **extracted.raw,
        "front_matter_text": extracted.front_matter_text[:20_000],
    }
    props["_raw"] = raw
    client.update_node(book["id"], properties=props)
    return summary
