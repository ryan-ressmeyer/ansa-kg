"""Manual DOI override support for paper nodes."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from urllib.parse import unquote

import httpx

from ansa_papers.metadata_resolver import (
    CROSSREF_BASE,
    _crossref_headers,
    _crossref_msg_to_resolved,
    _rebuild_authored_by,
)

_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$", re.IGNORECASE)


class DOIOverrideError(ValueError):
    """Raised when a requested DOI override cannot be applied."""


@dataclass
class DOIOverrideResult:
    paper_id: str
    status: str  # updated | dry-run | cleared
    old_doi: str | None
    new_doi: str | None
    source: str
    fetched: bool
    title: str | None = None
    year: int | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def normalize_doi(raw: str) -> str:
    """Normalize bare DOI, DOI URL, or doi:-prefixed input."""
    value = unquote((raw or "").strip())
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^doi:\s*", "", value, flags=re.IGNORECASE)
    value = value.strip().strip("<>").rstrip(".,;)")
    value = value.lower()
    if not _DOI_RE.match(value):
        raise DOIOverrideError(f"invalid DOI: {raw!r}")
    return value


def _find_duplicate(client, *, paper_id: str, doi: str) -> dict | None:
    hits = client.query({"type": "paper", "where": {"doi": doi}, "limit": 2})
    for hit in hits:
        if str(hit["id"]) != str(paper_id):
            return hit
    return None


def _fetch_crossref(doi: str, *, http: httpx.Client | None = None):
    own_http = http is None
    http = http or httpx.Client(timeout=30, follow_redirects=True)
    try:
        response = http.get(f"{CROSSREF_BASE}/{doi}", headers=_crossref_headers())
        if response.status_code == 404:
            raise DOIOverrideError(f"Crossref has no record for DOI {doi}")
        response.raise_for_status()
        msg = response.json().get("message")
    except DOIOverrideError:
        raise
    except (httpx.HTTPError, ValueError, KeyError) as e:
        raise DOIOverrideError(f"Crossref lookup failed for DOI {doi}: {type(e).__name__}") from e
    finally:
        if own_http:
            http.close()

    resolved = _crossref_msg_to_resolved(
        msg, source="doi-override-crossref", score=None,
    ) if msg else None
    if resolved is None:
        raise DOIOverrideError(f"Crossref returned no usable metadata for DOI {doi}")
    return resolved


def set_paper_doi(
    client,
    paper_id: str,
    doi: str,
    *,
    fetch: bool = True,
    http: httpx.Client | None = None,
    dry_run: bool = False,
    rebuild_authors: bool = True,
) -> DOIOverrideResult:
    """Set a paper's DOI, optionally refreshing metadata from Crossref.

    The supplied DOI is authoritative. Crossref metadata, when fetched,
    rewrites descriptive fields while preserving identity/storage/enrichment
    fields such as citekey, pdf, text, and embeddings.
    """
    normalized = normalize_doi(doi)
    paper = client.get_node(paper_id)
    if paper.get("type") != "paper":
        raise DOIOverrideError(f"node {paper_id} is not a paper")

    duplicate = _find_duplicate(client, paper_id=paper_id, doi=normalized)
    if duplicate is not None:
        citekey = (duplicate.get("properties") or {}).get("citekey")
        suffix = f" (citekey={citekey})" if citekey else ""
        raise DOIOverrideError(f"DOI {normalized} is already used by paper {duplicate['id']}{suffix}")

    props = dict(paper.get("properties") or {})
    old_doi = props.get("doi")
    resolved = _fetch_crossref(normalized, http=http) if fetch else None

    new_props = dict(props)
    new_props["doi"] = normalized
    # The caller named this DOI explicitly, so it outranks anything scraped.
    new_props["doi_source"] = "user"
    if resolved is not None:
        new_props["title"] = resolved.title
        new_props["metadata_source"] = "doi-override-crossref"
        new_props.pop("metadata_score", None)
        if resolved.year is not None:
            new_props["year"] = resolved.year
        if resolved.abstract:
            new_props["abstract"] = resolved.abstract
        if resolved.journal:
            new_props["journal"] = resolved.journal
        raw = dict(new_props.get("_raw") or {})
        raw.update(resolved.raw)
        new_props["_raw"] = raw
        source = "doi-override-crossref"
        title = resolved.title
        year = resolved.year
    else:
        new_props["metadata_source"] = "doi-override"
        source = "doi-override"
        title = new_props.get("title")
        year = new_props.get("year")

    status = "dry-run" if dry_run else "updated"
    result = DOIOverrideResult(
        paper_id=str(paper_id),
        status=status,
        old_doi=old_doi,
        new_doi=normalized,
        source=source,
        fetched=fetch,
        title=title,
        year=year,
    )
    if dry_run:
        return result

    client.update_node(paper_id, properties=new_props)
    if resolved is not None and rebuild_authors and resolved.authors:
        _rebuild_authored_by(client, paper_id, resolved.authors)

    # DOI changed → any cite_candidate dangling on the new DOI now resolves.
    # Also re-extract: a Crossref fetch may have populated `_raw.crossref.reference[]`
    # for the first time.
    if _env_flag("ANSA_AUTO_CITES", True):
        try:
            from ansa_papers.citations import (
                materialize_cites,
                reconcile_candidates_for_paper,
            )

            materialize_cites(client, paper_id)
            reconcile_candidates_for_paper(client, paper_id)
        except Exception:
            pass

    return result


def clear_paper_doi(client, paper_id: str) -> DOIOverrideResult:
    """Unset a paper's DOI and its metadata-verify provenance.

    Drops `doi`, `doi_source`, `metadata_source`, `metadata_score`. Leaves
    `_raw`, title, year, authors, citekey, pdf, text, and embeddings
    untouched. Idempotent.
    """
    paper = client.get_node(paper_id)
    if paper.get("type") != "paper":
        raise DOIOverrideError(f"node {paper_id} is not a paper")

    props = dict(paper.get("properties") or {})
    old_doi = props.get("doi")
    new_props = {
        k: v for k, v in props.items()
        if k not in ("doi", "doi_source", "metadata_source", "metadata_score")
    }

    client.update_node(paper_id, properties=new_props)

    return DOIOverrideResult(
        paper_id=str(paper_id),
        status="cleared",
        old_doi=old_doi,
        new_doi=None,
        source="doi-cleared",
        fetched=False,
        title=new_props.get("title"),
        year=new_props.get("year"),
    )


def _env_flag(name: str, default: bool) -> bool:
    import os
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")
