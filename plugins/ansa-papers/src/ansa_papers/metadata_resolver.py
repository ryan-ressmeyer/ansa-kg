"""Authoritative metadata resolution.

Given a candidate set extracted from a PDF (titles, DOIs, arXiv ids,
first-page text), consult Crossref and Semantic Scholar to find a
canonical record. Returns ``ResolvedMeta`` on a confident match, ``None``
otherwise.

Resolution chain, stopping on the first confident match:

  1. **DOI candidates** — fetch Crossref ``/works/{doi}``. If the
     candidate set has a title, the returned title must match one of the
     title candidates above the score threshold; otherwise the DOI is
     accepted unconditionally (DOI is authoritative).
  2. **Crossref title search** — for each title candidate,
     ``/works?query.bibliographic=<title>&query.author=<first-author>``.
     Score each hit's title against the candidate; best score above
     threshold wins.
  3. **Semantic Scholar match** — ``/graph/v1/paper/search/match`` for
     each title candidate, throttled to ``S2_MIN_INTERVAL`` seconds
     between calls. ``S2_API_KEY`` env var, when set, is sent as
     ``x-api-key``.
  4. **Crossref bibliographic fallback** — ``query.bibliographic`` with
     the first-page snippet, useful when no clean title was extracted.

When nothing matches the resolver returns ``None`` and the caller is
expected to fall back to local extraction with
``metadata_source="pdf-extracted"``.

The module exposes a ``resolve()`` function plus the dataclasses that
back it. Network calls go through an injected ``httpx.Client`` so tests
can use ``httpx.MockTransport``.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field

import httpx
from rapidfuzz import fuzz

logger = logging.getLogger(__name__)

CROSSREF_BASE = "https://api.crossref.org/works"
S2_BASE = "https://api.semanticscholar.org/graph/v1"
def _default_ua() -> str:
    """Contact User-Agent for polite API access. Set ANSA_CONTACT_EMAIL to
    embed a `mailto:`; otherwise fall back to the project URL."""
    email = os.environ.get("ANSA_CONTACT_EMAIL", "").strip()
    contact = f"mailto:{email}" if email else "+https://github.com/ryan-ressmeyer/ansa-kg"
    return f"ansa-kg/0.x ({contact})"

# Title-similarity threshold (rapidfuzz ratio after case/whitespace normalization).
# 90 is strict enough to reject subset false positives but tolerates case and
# punctuation drift between PDF text and API records.
TITLE_MATCH_THRESHOLD = 90
# Score range to log for tuning visibility.
NEAR_MISS_FLOOR = 80

# S2 rate-limit floor. The published limit for keyed requests is
# generous, but the user has observed ~1s practical floor — we honor it.
S2_MIN_INTERVAL = 1.1


@dataclass
class ResolverCandidates:
    """What the PDF extractor handed us."""

    title_candidates: list[str] = field(default_factory=list)
    doi_candidates: list[str] = field(default_factory=list)
    arxiv_candidates: list[str] = field(default_factory=list)
    first_page_text: str = ""

    @classmethod
    def from_extracted(cls, extracted) -> "ResolverCandidates":
        return cls(
            title_candidates=list(extracted.title_candidates or []),
            doi_candidates=list(extracted.doi_candidates or []),
            arxiv_candidates=list(extracted.arxiv_candidates or []),
            first_page_text=extracted.first_page_text or "",
        )


@dataclass
class ResolvedMeta:
    """Authoritative metadata payload."""

    title: str
    authors: list[str]
    year: int | None = None
    doi: str | None = None
    abstract: str | None = None
    journal: str | None = None
    source: str = "unknown"  # crossref-doi | crossref-title | s2-match | crossref-bib
    score: int | None = None  # match score (0-100); None for DOI-authoritative
    raw: dict = field(default_factory=dict)


# ---------- S2 rate limiter ---------------------------------------------


class _S2RateLimiter:
    """Process-wide minimum-interval gate for Semantic Scholar."""

    def __init__(self, min_interval: float = S2_MIN_INTERVAL):
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delta = now - self._last
            if delta < self.min_interval:
                time.sleep(self.min_interval - delta)
            self._last = time.monotonic()


_s2_limiter = _S2RateLimiter()


def _s2_headers() -> dict:
    h = {"User-Agent": _default_ua(), "Accept": "application/json"}
    key = os.environ.get("S2_API_KEY")
    if key:
        h["x-api-key"] = key
    return h


def _crossref_headers() -> dict:
    return {
        "User-Agent": os.environ.get("ANSA_CROSSREF_UA", _default_ua()),
        "Accept": "application/json",
    }


# ---------- scoring ------------------------------------------------------


def _norm_title(s: str) -> str:
    return " ".join((s or "").casefold().split()).strip()


def _usable_title_query(title: str) -> bool:
    """Reject masthead fragments that create high-scoring subset matches."""
    norm = _norm_title(title)
    words = [w for w in norm.split() if any(ch.isalnum() for ch in w)]
    return len(norm) >= 15 and len(words) >= 2


def _crossref_type_is_paper(msg: dict) -> bool:
    kind = (msg.get("type") or "").lower()
    if not kind:
        return True
    return kind in {
        "book-chapter",
        "journal-article",
        "posted-content",
        "proceedings-article",
        "reference-entry",
        "report",
    }


def _score_title(a: str, b: str) -> int:
    if not a or not b:
        return 0
    return int(fuzz.ratio(_norm_title(a), _norm_title(b)))


def _score_title_for_doi(candidate: str, resolved_title: str) -> int:
    """DOI validation allows a title with a short appended byline.

    Some PDFs glue the first author to the extracted title. Accept that
    pattern for DOI validation while still rejecting short masthead subsets.
    """
    score = _score_title(candidate, resolved_title)
    if score >= TITLE_MATCH_THRESHOLD:
        return score
    a = _norm_title(candidate).strip(" .:;,-")
    b = _norm_title(resolved_title).strip(" .:;,-")
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    extra = longer.replace(shorter, "", 1).strip(" .:;,-") if shorter in longer else ""
    if (
        len(shorter) >= 15
        and extra
        and len(extra) <= 20
        and len(extra.split()) <= 3
        and fuzz.token_set_ratio(a, b) >= TITLE_MATCH_THRESHOLD
    ):
        return TITLE_MATCH_THRESHOLD
    return score


def _best_title_score(title: str, candidates: list[str]) -> int:
    if not title:
        return 0
    best = 0
    for c in candidates:
        s = _score_title_for_doi(c, title)
        if s > best:
            best = s
    return best


# ---------- crossref -----------------------------------------------------


def _strip_jats(text: str | None) -> str | None:
    import re
    if not text:
        return None
    return re.sub(r"<[^>]+>", "", text).strip() or None


def _crossref_msg_to_resolved(msg: dict, *, source: str, score: int | None) -> ResolvedMeta | None:
    title = (msg.get("title") or [""])[0].strip()
    if not title:
        return None
    issued = (msg.get("issued") or {}).get("date-parts") or [[]]
    year = issued[0][0] if issued and issued[0] else None
    journal = (msg.get("container-title") or [""])[0] or None
    abstract = _strip_jats(msg.get("abstract"))
    doi = msg.get("DOI")
    authors: list[str] = []
    for a in msg.get("author") or []:
        family = (a.get("family") or "").strip()
        given = (a.get("given") or "").strip()
        if family and given:
            authors.append(f"{family}, {given}")
        elif family or given:
            authors.append(family or given)
    return ResolvedMeta(
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        abstract=abstract,
        journal=journal,
        source=source,
        score=score,
        raw={"crossref": msg},
    )


def _try_crossref_doi(
    http: httpx.Client, doi: str, candidates: ResolverCandidates,
) -> ResolvedMeta | None:
    try:
        r = http.get(f"{CROSSREF_BASE}/{doi}", headers=_crossref_headers())
        if r.status_code != 200:
            return None
        msg = r.json().get("message")
    except (httpx.HTTPError, ValueError, KeyError):
        return None
    if not msg:
        return None
    if not _crossref_type_is_paper(msg):
        logger.info(
            "crossref-doi %s: rejected non-paper type %r",
            doi, msg.get("type"),
        )
        return None
    resolved = _crossref_msg_to_resolved(msg, source="crossref-doi", score=None)
    if not resolved:
        return None
    # If we have title candidates, the DOI must match one of them.
    # Otherwise the DOI may have come from a citation rather than the
    # paper's own metadata.
    if candidates.title_candidates:
        score = _best_title_score(resolved.title, candidates.title_candidates)
        if score < TITLE_MATCH_THRESHOLD:
            logger.info(
                "crossref-doi %s: title %r vs candidates scored %d (threshold %d)",
                doi, resolved.title, score, TITLE_MATCH_THRESHOLD,
            )
            return None
        resolved.score = score
    return resolved


def _try_crossref_title_search(
    http: httpx.Client, title: str, first_author: str | None,
) -> ResolvedMeta | None:
    params = {"query.bibliographic": title, "rows": "5"}
    if first_author:
        params["query.author"] = first_author
    try:
        r = http.get(CROSSREF_BASE, headers=_crossref_headers(), params=params)
        if r.status_code != 200:
            return None
        items = (r.json().get("message") or {}).get("items") or []
    except (httpx.HTTPError, ValueError, KeyError):
        return None

    best_resolved: ResolvedMeta | None = None
    best_score = 0
    if not _usable_title_query(title):
        return None

    for msg in items:
        if not _crossref_type_is_paper(msg):
            continue
        cand_title = (msg.get("title") or [""])[0]
        score = _score_title(title, cand_title)
        if score > best_score:
            best_resolved = _crossref_msg_to_resolved(
                msg, source="crossref-title", score=score,
            )
            best_score = score
    if best_score < TITLE_MATCH_THRESHOLD:
        if best_score >= NEAR_MISS_FLOOR and best_resolved is not None:
            logger.info(
                "crossref-title near-miss for %r: %r scored %d",
                title, best_resolved.title, best_score,
            )
        return None
    return best_resolved


# ---------- semantic scholar --------------------------------------------


def _s2_paper_to_resolved(paper: dict, *, score: int) -> ResolvedMeta | None:
    title = (paper.get("title") or "").strip()
    if not title:
        return None
    authors: list[str] = []
    for a in paper.get("authors") or []:
        name = (a.get("name") or "").strip()
        if name:
            authors.append(name)
    year = paper.get("year")
    doi = ((paper.get("externalIds") or {}).get("DOI"))
    venue = paper.get("venue") or None
    abstract = paper.get("abstract") or None
    return ResolvedMeta(
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        abstract=abstract,
        journal=venue,
        source="s2-match",
        score=score,
        raw={"semantic_scholar": paper},
    )


def _try_s2_match(
    http: httpx.Client, title: str,
) -> ResolvedMeta | None:
    _s2_limiter.wait()
    fields = "title,authors,year,abstract,venue,externalIds"
    params = {"query": title, "fields": fields}
    try:
        r = http.get(
            f"{S2_BASE}/paper/search/match",
            headers=_s2_headers(),
            params=params,
        )
        if r.status_code != 200:
            return None
        data = r.json()
    except (httpx.HTTPError, ValueError, KeyError):
        return None
    items = data.get("data") or []
    if not items:
        return None
    paper = items[0]
    cand_title = (paper.get("title") or "").strip()
    score = _score_title(title, cand_title)
    if score < TITLE_MATCH_THRESHOLD:
        if score >= NEAR_MISS_FLOOR:
            logger.info(
                "s2-match near-miss for %r: %r scored %d", title, cand_title, score,
            )
        return None
    return _s2_paper_to_resolved(paper, score=score)


# ---------- entry point --------------------------------------------------


def _last_name_token(author: str) -> str:
    a = (author or "").strip()
    if "," in a:
        a = a.split(",", 1)[0]
    else:
        parts = a.split()
        a = parts[-1] if parts else a
    import unicodedata
    a = unicodedata.normalize("NFKD", a).encode("ascii", "ignore").decode()
    return "".join(ch for ch in a if ch.isalnum()).lower()


def _authors_overlap(a: list[str], b: list[str]) -> bool:
    """At least one shared last-name token. Empty side → True (no signal)."""
    if not a or not b:
        return True
    set_a = {_last_name_token(x) for x in a if _last_name_token(x)}
    set_b = {_last_name_token(x) for x in b if _last_name_token(x)}
    if not set_a or not set_b:
        return True
    return bool(set_a & set_b)


def resolve(
    candidates: ResolverCandidates,
    *,
    http: httpx.Client | None = None,
    use_s2: bool = True,
    prior_authors: list[str] | None = None,
) -> ResolvedMeta | None:
    """Return canonical metadata for the candidate set, or ``None``.

    ``prior_authors`` are the authors already known for the paper
    (from extraction or existing ``authored_by`` edges). When supplied,
    non-DOI matches must share at least one last name with the resolved
    record — guards against token-set-identical title false positives
    (e.g. "Attention Is All You Need" vs "Is Attention All You Need?").
    DOI matches are unaffected (DOI is authoritative).

    The caller owns the ``http`` client when supplied; if not, we build
    one and tear it down before returning.
    """
    own_http = http is None
    http = http or httpx.Client(timeout=30, follow_redirects=True)

    def _author_guard(resolved: ResolvedMeta | None) -> ResolvedMeta | None:
        if resolved is None:
            return None
        if not _authors_overlap(prior_authors or [], resolved.authors):
            logger.info(
                "%s: rejected — authors %r disjoint from prior %r",
                resolved.source, resolved.authors, prior_authors,
            )
            return None
        return resolved

    try:
        # 1. DOI candidates → Crossref by DOI. (No author guard: DOI authoritative.)
        for doi in candidates.doi_candidates:
            resolved = _try_crossref_doi(http, doi, candidates)
            if resolved:
                return resolved

        # 2. Crossref title search per candidate.
        first_author = None  # candidates don't carry author list yet
        for title in candidates.title_candidates:
            resolved = _author_guard(
                _try_crossref_title_search(http, title, first_author),
            )
            if resolved:
                return resolved

        # 3. Semantic Scholar match per candidate (rate-limited).
        if use_s2:
            for title in candidates.title_candidates:
                resolved = _author_guard(_try_s2_match(http, title))
                if resolved:
                    return resolved

        # 4. Crossref bibliographic fallback using first-page text.
        snippet = (candidates.first_page_text or "").strip()
        if snippet:
            snippet = snippet[:300]
            resolved = _author_guard(
                _try_crossref_title_search(http, snippet, None),
            )
            if resolved:
                return resolved

        return None
    finally:
        if own_http:
            http.close()


# ---------- backfill ----------------------------------------------------


@dataclass
class VerifyResult:
    paper_id: str
    citekey: str | None
    status: str  # matched | no-change | skipped:<reason> | failed:<reason>
    source: str | None = None
    score: int | None = None
    old_title: str | None = None
    new_title: str | None = None
    dry_run: bool = False


def _candidates_for_paper(paper: dict, *, get_pdf_bytes) -> ResolverCandidates:
    """Build a ResolverCandidates from a paper node.

    Re-extracts from the stored PDF when ``_raw.pdf_meta`` is missing or
    has no candidates. ``get_pdf_bytes`` is a callable so the caller
    controls how PDF bytes are fetched (via Client / direct storage /
    skipped). Returns empty candidates if no PDF is available.
    """
    props = paper.get("properties") or {}
    raw = (props.get("_raw") or {}).get("pdf_meta") or {}

    # Cached candidate sets from the original extraction.
    title_cands = list(raw.get("title_candidates") or [])
    doi_cands = list(raw.get("doi_candidates") or [])
    arxiv_cands = list(raw.get("arxiv_candidates") or [])
    snippet = raw.get("first_page_text") or ""

    # Re-extract from the stored PDF whenever the cached candidate sets
    # are missing or thin — this is the common case for legacy imports
    # (pre-resolver), where `_raw.pdf_meta` only carries the old
    # single-best fields. Also re-extract when legacy caches lack
    # first-page text; that tells us they predate the richer candidate
    # capture needed for old journal-masthead PDFs.
    needs_reextract = (not title_cands and not doi_cands) or not snippet
    did_reextract = False
    extracted_doi_keys: set[str] = set()
    if needs_reextract and get_pdf_bytes is not None:
        data = get_pdf_bytes()
        if data:
            from ansa_papers import pdf_meta
            extracted = pdf_meta.extract(data)
            did_reextract = True
            if extracted.title and extracted.title not in title_cands:
                title_cands.append(extracted.title)
            for c in extracted.title_candidates:
                if c not in title_cands:
                    title_cands.append(c)
            for c in extracted.doi_candidates:
                extracted_doi_keys.add(c.lower())
                if c not in doi_cands:
                    doi_cands.append(c)
            for c in extracted.arxiv_candidates:
                if c not in arxiv_cands:
                    arxiv_cands.append(c)
            if not snippet:
                snippet = extracted.first_page_text

    # Fold in the paper's stored title/doi after re-extraction. Stored
    # DOI can be poisoned by a previous bad resolver pass; when fresh PDF
    # evidence exists and the stored DOI was not found in the PDF, don't
    # let a stored title+DOI pair validate itself.
    if (t := (props.get("title") or "").strip()) and t not in title_cands:
        title_cands.insert(0, t)
    if d := props.get("doi"):
        d_key = str(d).lower()
        current_source = props.get("metadata_source") or ""
        skip_poisoned_stored_doi = (
            did_reextract
            and d_key not in extracted_doi_keys
            and current_source in {"crossref-doi", "crossref-title"}
        )
        if not skip_poisoned_stored_doi and d not in doi_cands:
            doi_cands.insert(0, d)

    return ResolverCandidates(
        title_candidates=title_cands,
        doi_candidates=doi_cands,
        arxiv_candidates=arxiv_cands,
        first_page_text=snippet,
    )


def verify_paper(
    client,
    paper_id: str,
    *,
    http: httpx.Client | None = None,
    use_s2: bool = True,
    force: bool = False,
    dry_run: bool = False,
    rebuild_authors: bool = True,
) -> VerifyResult:
    """Re-resolve metadata for an existing paper and update it in place.

    Skips papers already verified (``metadata_source != "pdf-extracted"``)
    unless ``force`` is set. Rebuilds ``authored_by`` edges to the
    canonical author list when a match is found and ``rebuild_authors``
    is true. Returns a ``VerifyResult`` summary.
    """
    paper = client.get_node(paper_id)
    props = paper.get("properties") or {}
    citekey = props.get("citekey")
    old_title = props.get("title")
    current_source = props.get("metadata_source")

    if not force and current_source and current_source != "pdf-extracted":
        return VerifyResult(
            paper_id=paper_id, citekey=citekey,
            status=f"skipped:already-{current_source}",
            old_title=old_title, dry_run=dry_run,
        )

    def _get_pdf_bytes() -> bytes | None:
        pdf_ref = props.get("pdf") or {}
        path = pdf_ref.get("path") or ""
        # Path is "papers/pdfs/<file>" — split into (plugin, root, rest).
        parts = path.split("/", 2)
        if len(parts) != 3:
            return None
        plugin, root, rest = parts
        try:
            return client.get_file(plugin, root, rest)
        except Exception:
            return None

    candidates = _candidates_for_paper(paper, get_pdf_bytes=_get_pdf_bytes)
    if not candidates.title_candidates and not candidates.doi_candidates:
        return VerifyResult(
            paper_id=paper_id, citekey=citekey,
            status="failed:no-candidates", old_title=old_title, dry_run=dry_run,
        )

    # Collect existing authors so the resolver can reject title-only
    # matches against a paper with disjoint authorship.
    prior_authors: list[str] = []
    for e in client.list_edges(source=paper_id, type="authored_by"):
        try:
            a = client.get_node(e["target"])
            name = (a.get("properties") or {}).get("name")
            if name:
                prior_authors.append(name)
        except Exception:
            pass

    try:
        resolved = resolve(
            candidates, http=http, use_s2=use_s2, prior_authors=prior_authors,
        )
    except Exception as e:
        return VerifyResult(
            paper_id=paper_id, citekey=citekey,
            status=f"failed:resolver:{type(e).__name__}",
            old_title=old_title, dry_run=dry_run,
        )

    if not resolved:
        return VerifyResult(
            paper_id=paper_id, citekey=citekey,
            status="failed:no-match", old_title=old_title, dry_run=dry_run,
        )

    # Build new property set; preserve fields the resolver doesn't speak
    # to (citekey, pdf, text*, embedding*).
    new_props = dict(props)
    new_props["title"] = resolved.title
    new_props["metadata_source"] = resolved.source
    if resolved.score is not None:
        new_props["metadata_score"] = resolved.score
    elif "metadata_score" in new_props:
        del new_props["metadata_score"]
    if resolved.year is not None:
        new_props["year"] = resolved.year
    if resolved.doi:
        new_props["doi"] = resolved.doi
        new_props["doi_source"] = resolved.source
    if resolved.abstract:
        new_props["abstract"] = resolved.abstract
    if resolved.journal:
        new_props["journal"] = resolved.journal
    raw = dict(new_props.get("_raw") or {})
    raw.update(resolved.raw)
    new_props["_raw"] = raw

    if dry_run:
        return VerifyResult(
            paper_id=paper_id, citekey=citekey, status="matched",
            source=resolved.source, score=resolved.score,
            old_title=old_title, new_title=resolved.title, dry_run=True,
        )

    client.update_node(paper_id, properties=new_props)

    if rebuild_authors and resolved.authors:
        _rebuild_authored_by(client, paper_id, resolved.authors)

    return VerifyResult(
        paper_id=paper_id, citekey=citekey, status="matched",
        source=resolved.source, score=resolved.score,
        old_title=old_title, new_title=resolved.title, dry_run=False,
    )


def _rebuild_authored_by(
    client, paper_id: str, author_names: list[str],
    *, provenance: str = "metadata-verify",
) -> None:
    """Replace the paper's authored_by edges with edges to the named authors.

    Existing authored_by edges are deleted; orphan author nodes are *not*
    cleaned up (other papers may still reference them). `provenance` stamps
    both newly-created author nodes and the rebuilt edges — callers pass
    "manual" for hand edits, leaving the default "metadata-verify" for
    automated metadata resolution.
    """
    existing = client.list_edges(source=paper_id, type="authored_by")
    for e in existing:
        try:
            client.delete_edge(e["id"])
        except Exception:
            pass

    for pos, name in enumerate(author_names):
        hits = client.query({"type": "author", "where": {"name": name}, "limit": 1})
        if hits:
            author = hits[0]
        else:
            author = client.add_node(
                type="author", properties={"name": name}, provenance=provenance,
            )
        try:
            client.add_edge(
                source=paper_id, target=author["id"],
                type="authored_by", properties={"position": pos},
                provenance=provenance,
            )
        except Exception:
            pass
