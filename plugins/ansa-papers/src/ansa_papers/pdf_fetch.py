"""Best-effort PDF retrieval for papers that have a DOI/arXiv id but no PDF.

Tiered resolver:

  Tier A — published version of record
    - Unpaywall `best_oa_location` when version == publishedVersion
    - Crossref `link[]` (cached on the paper as `_raw.crossref.link`)
    - OpenAlex `primary_location.pdf_url` (is_oa=True)

  Tier B — accepted manuscript / repository copy
    - Unpaywall `oa_locations[]` with version == acceptedVersion
    - Europe PMC `fullTextUrlList` (pdf + Open access)

  Tier C — preprint
    - arXiv (direct, when `properties.arxiv_id` is known)
    - bioRxiv / medRxiv

  Last resort — only when every discovered candidate failed
    - arXiv search by DOI and title, title-guarded. Recovers
      journal-plus-preprint papers whose publisher link is broken, which
      Tier C's direct resolver misses because it needs a known `arxiv_id`.

Resolvers never raise on network failure; they return [] and record an
entry in `candidates_tried`. The fetcher iterates the merged candidate
list, downloads the first one that yields a PDF, and stops.

Env knobs:
  ANSA_PDF_FETCH=1                 master switch (auto-call after import)
  ANSA_PDF_FETCH_TIERS="A,B,C"     which tiers to attempt
  ANSA_UNPAYWALL_EMAIL=…           required for Unpaywall (skip if absent)
  ANSA_PDF_FETCH_MAX_BYTES=80000000  per-download size cap
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable
from uuid import UUID

import httpx
from rapidfuzz import fuzz

from ansa_cli.client import Client, ClientError
from ansa_papers.metadata_resolver import TITLE_MATCH_THRESHOLD


DEFAULT_TIERS = ("A", "B", "C")
DEFAULT_MAX_BYTES = 80_000_000
DEFAULT_TIMEOUT = 30.0
_PDF_MAGIC = b"%PDF-"


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in ("0", "false", "no", "")


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _parse_tiers(raw: str) -> tuple[str, ...]:
    """'a, B' -> ('A', 'B'): the env var's and CLI's comma form."""
    return tuple(p.strip().upper() for p in raw.split(",") if p.strip())


def _env_tiers() -> tuple[str, ...]:
    return _parse_tiers(os.environ.get("ANSA_PDF_FETCH_TIERS") or "") or DEFAULT_TIERS


@dataclass
class PdfCandidate:
    url: str
    tier: str                    # "A" | "B" | "C"
    version: str | None          # "publishedVersion" | "acceptedVersion" | "submittedVersion" | "preprint" | None
    source: str                  # "unpaywall" | "crossref-link" | "openalex" | "europepmc" | "arxiv" | "biorxiv" | "medrxiv"
    license: str | None = None
    raw: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "url": self.url,
            "tier": self.tier,
            "version": self.version,
            "source": self.source,
            "license": self.license,
        }


@dataclass
class PdfFetchResult:
    status: str                                 # "fetched" | "skipped:already_present" | "no_candidates" | "all_failed" | "disabled"
    paper_id: str
    citekey: str | None = None
    candidate: PdfCandidate | None = None
    candidates_tried: list[dict] = field(default_factory=list)
    content_hash: str | None = None
    size_bytes: int | None = None
    text_status: str | None = None

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "paper_id": self.paper_id,
            "citekey": self.citekey,
            "candidate": self.candidate.as_dict() if self.candidate else None,
            "candidates_tried": self.candidates_tried,
            "content_hash": self.content_hash,
            "size_bytes": self.size_bytes,
            "text_status": self.text_status,
        }


# ---------- candidate resolvers -----------------------------------------


def _unpaywall_url(doi: str, email: str) -> str:
    return f"https://api.unpaywall.org/v2/{doi}?email={email}"


def _resolve_unpaywall(
    props: dict, http: httpx.Client, attempts: list[dict],
) -> list[PdfCandidate]:
    doi = (props.get("doi") or "").strip()
    if not doi:
        return []
    email = os.environ.get("ANSA_UNPAYWALL_EMAIL", "").strip()
    if not email:
        attempts.append({
            "source": "unpaywall",
            "error": "missing ANSA_UNPAYWALL_EMAIL",
        })
        return []

    url = _unpaywall_url(doi, email)
    try:
        r = http.get(url, timeout=DEFAULT_TIMEOUT)
    except httpx.HTTPError as e:
        attempts.append({"source": "unpaywall", "error": f"http:{type(e).__name__}"})
        return []
    if r.status_code != 200:
        attempts.append({
            "source": "unpaywall", "url": url, "http_status": r.status_code,
        })
        return []
    try:
        data = r.json()
    except Exception:
        attempts.append({"source": "unpaywall", "error": "non-json response"})
        return []

    out: list[PdfCandidate] = []
    # Walk every oa_location; tier by version, prefer publisher hosts.
    locations = data.get("oa_locations") or []
    if data.get("best_oa_location"):
        # Make sure best_oa_location is considered first in stable order.
        best = data["best_oa_location"]
        locations = [best] + [loc for loc in locations if loc is not best]

    for loc in locations:
        pdf_url = (loc or {}).get("url_for_pdf") or (loc or {}).get("url")
        if not pdf_url:
            continue
        version = (loc or {}).get("version")
        host_type = (loc or {}).get("host_type")
        if version == "publishedVersion":
            tier = "A"
        elif version == "acceptedVersion":
            tier = "B"
        else:
            tier = "C"
        out.append(PdfCandidate(
            url=pdf_url,
            tier=tier,
            version=version,
            source="unpaywall",
            license=(loc or {}).get("license"),
            raw={"host_type": host_type, "endpoint": (loc or {}).get("endpoint_id")},
        ))
    return out


def _resolve_crossref_link(
    props: dict, http: httpx.Client, attempts: list[dict],
) -> list[PdfCandidate]:
    """Use the cached Crossref message — no extra network."""
    raw = (props.get("_raw") or {}).get("crossref") or {}
    links = raw.get("link") or []
    out: list[PdfCandidate] = []
    for link in links:
        if not isinstance(link, dict):
            continue
        url = link.get("URL") or link.get("url")
        ctype = (link.get("content-type") or "").lower()
        intent = (link.get("intended-application") or "").lower()
        if not url:
            continue
        if "pdf" not in ctype and not url.lower().endswith(".pdf"):
            continue
        # text-mining links are the OA-friendly path; similarity-checking is fine too.
        if intent and intent not in ("text-mining", "similarity-checking", "unspecified"):
            continue
        out.append(PdfCandidate(
            url=url,
            tier="A",
            version="publishedVersion",
            source="crossref-link",
            license=None,
            raw={"intended_application": intent or None},
        ))
    return out


def _resolve_openalex(
    props: dict, http: httpx.Client, attempts: list[dict],
) -> list[PdfCandidate]:
    doi = (props.get("doi") or "").strip()
    if not doi:
        return []
    url = f"https://api.openalex.org/works/doi:{doi}"
    try:
        r = http.get(url, timeout=DEFAULT_TIMEOUT)
    except httpx.HTTPError as e:
        attempts.append({"source": "openalex", "error": f"http:{type(e).__name__}"})
        return []
    if r.status_code != 200:
        attempts.append({
            "source": "openalex", "url": url, "http_status": r.status_code,
        })
        return []
    try:
        data = r.json()
    except Exception:
        attempts.append({"source": "openalex", "error": "non-json response"})
        return []
    if not data.get("open_access", {}).get("is_oa"):
        return []
    out: list[PdfCandidate] = []
    primary = data.get("primary_location") or {}
    pdf_url = primary.get("pdf_url")
    if pdf_url:
        version = (primary.get("version") or "").strip() or None
        # OpenAlex versions: "publishedVersion" / "acceptedVersion" / "submittedVersion"
        if version == "publishedVersion":
            tier = "A"
        elif version == "acceptedVersion":
            tier = "B"
        else:
            tier = "C"
        out.append(PdfCandidate(
            url=pdf_url, tier=tier, version=version, source="openalex",
            license=primary.get("license"),
            raw={"is_primary": True},
        ))
    for loc in data.get("locations") or []:
        if loc is primary:
            continue
        pdf_url = (loc or {}).get("pdf_url")
        if not pdf_url:
            continue
        version = (loc or {}).get("version") or None
        if version == "publishedVersion":
            tier = "A"
        elif version == "acceptedVersion":
            tier = "B"
        else:
            tier = "C"
        out.append(PdfCandidate(
            url=pdf_url, tier=tier, version=version, source="openalex",
            license=(loc or {}).get("license"),
        ))
    return out


def _resolve_europepmc(
    props: dict, http: httpx.Client, attempts: list[dict],
) -> list[PdfCandidate]:
    doi = (props.get("doi") or "").strip()
    if not doi:
        return []
    url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
    params = {"query": f"DOI:{doi}", "resultType": "core", "format": "json"}
    try:
        r = http.get(url, params=params, timeout=DEFAULT_TIMEOUT)
    except httpx.HTTPError as e:
        attempts.append({"source": "europepmc", "error": f"http:{type(e).__name__}"})
        return []
    if r.status_code != 200:
        attempts.append({
            "source": "europepmc", "url": url, "http_status": r.status_code,
        })
        return []
    try:
        data = r.json()
    except Exception:
        attempts.append({"source": "europepmc", "error": "non-json response"})
        return []
    results = (data.get("resultList") or {}).get("result") or []
    out: list[PdfCandidate] = []
    for hit in results:
        urls = ((hit.get("fullTextUrlList") or {}).get("fullTextUrl")) or []
        for u in urls:
            if (u.get("documentStyle") or "").lower() != "pdf":
                continue
            if (u.get("availability") or "").lower() not in ("open access", "free"):
                continue
            pdf_url = u.get("url")
            if not pdf_url:
                continue
            out.append(PdfCandidate(
                url=pdf_url, tier="B", version="acceptedVersion",
                source="europepmc",
                license=None,
                raw={"site": u.get("site")},
            ))
    return out


def _resolve_arxiv(
    props: dict, http: httpx.Client, attempts: list[dict],
) -> list[PdfCandidate]:
    arxiv_id = (props.get("arxiv_id") or "").strip()
    if not arxiv_id:
        return []
    url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
    return [PdfCandidate(
        url=url, tier="C", version="preprint", source="arxiv", license=None,
        raw={"arxiv_id": arxiv_id},
    )]


def _resolve_biorxiv(
    props: dict, http: httpx.Client, attempts: list[dict],
) -> list[PdfCandidate]:
    doi = (props.get("doi") or "").strip().lower()
    if not doi:
        return []
    # bioRxiv DOIs start 10.1101/; medRxiv DOIs also start 10.1101/.
    if not doi.startswith("10.1101/"):
        return []
    out: list[PdfCandidate] = []
    for server in ("biorxiv", "medrxiv"):
        url = f"https://api.biorxiv.org/details/{server}/{doi}"
        try:
            r = http.get(url, timeout=DEFAULT_TIMEOUT)
        except httpx.HTTPError as e:
            attempts.append({"source": server, "error": f"http:{type(e).__name__}"})
            continue
        if r.status_code != 200:
            attempts.append({
                "source": server, "url": url, "http_status": r.status_code,
            })
            continue
        try:
            data = r.json()
        except Exception:
            attempts.append({"source": server, "error": "non-json response"})
            continue
        collection = data.get("collection") or []
        if not collection:
            continue
        # Latest version is typically last.
        latest = collection[-1]
        version = str(latest.get("version") or "1")
        pdf_url = f"https://www.{server}.org/content/{doi}v{version}.full.pdf"
        out.append(PdfCandidate(
            url=pdf_url, tier="C", version="preprint", source=server,
            license=latest.get("license"),
            raw={"version": version, "type": latest.get("type")},
        ))
        # bioRxiv/medRxiv share a DOI namespace but a paper lives on one
        # server — first success wins, skip the other server.
        break
    return out


_RESOLVERS = (
    _resolve_unpaywall,
    _resolve_crossref_link,
    _resolve_openalex,
    _resolve_europepmc,
    _resolve_arxiv,
    _resolve_biorxiv,
)


_PMC_HOST_RE = re.compile(
    r"^https?://(?:www\.)?(?:pmc\.)?ncbi\.nlm\.nih\.gov/(?:pmc/)?articles/"
)


def _should_skip_url(url: str) -> bool:
    """Drop URLs we know are programmatically inaccessible.

    PMC (ncbi.nlm.nih.gov/pmc/... and pmc.ncbi.nlm.nih.gov/...) now
    fronts every PDF endpoint with a JS proof-of-work challenge:
    requests get a 1.8 KB "Preparing to download..." HTML page instead
    of the PDF. Unpaywall still indexes PMC URLs as OA copies; we'd
    waste an attempt on every one. Europe PMC's resolver answers the
    "is this actually downloadable?" question authoritatively via
    `hasPDF` / `isOpenAccess`, so dropping PMC URLs here costs nothing.
    """
    return bool(_PMC_HOST_RE.match(url.strip()))


_SOURCE_PRIORITY = {
    "crossref-link": 0,
    "unpaywall": 1,
    "openalex": 2,
    "europepmc": 3,
    "arxiv": 4,
    "biorxiv": 5,
    "medrxiv": 5,
}


def find_candidates(
    props: dict, *, http: httpx.Client, tiers: Iterable[str] = DEFAULT_TIERS,
) -> tuple[list[PdfCandidate], list[dict]]:
    """Resolve all candidate PDFs for `props`, sorted best-first.

    Returns `(candidates, errors)` where `errors` is the per-resolver
    error log for transparency.
    """
    tier_set = {t.upper() for t in tiers}
    errors: list[dict] = []
    all_cands: list[PdfCandidate] = []
    for resolver in _RESOLVERS:
        try:
            cands = resolver(props, http, errors)
        except Exception as e:  # belt-and-suspenders
            errors.append({"source": resolver.__name__, "error": f"raised:{type(e).__name__}"})
            continue
        for c in cands:
            if c.tier not in tier_set:
                continue
            if _should_skip_url(c.url):
                continue
            all_cands.append(c)

    # Sort best-first, then dedupe so the highest-ranked of any URL wins.
    all_cands.sort(key=lambda c: (c.tier, _SOURCE_PRIORITY.get(c.source, 99)))
    seen: set[str] = set()
    deduped: list[PdfCandidate] = []
    for c in all_cands:
        k = c.url.strip().lower()
        if k in seen:
            continue
        seen.add(k)
        deduped.append(c)
    return deduped, errors


# ---------- last-resort arXiv lookup ------------------------------------

ARXIV_API = "https://export.arxiv.org/api/query"
_ARXIV_ABS_RE = re.compile(r"/abs/([^/\s]+)/?$")
_ATOM_NS = {"a": "http://www.w3.org/2005/Atom"}


def _norm_title(s: str) -> str:
    return " ".join((s or "").casefold().split()).strip()


def _parse_arxiv_feed(xml_text: str) -> list[tuple[str, str]]:
    """Return [(arxiv_id, title)] from an arXiv Atom response."""
    import xml.etree.ElementTree as ET

    root = ET.fromstring(xml_text)
    out: list[tuple[str, str]] = []
    for entry in root.findall("a:entry", _ATOM_NS):
        raw_id = (entry.findtext("a:id", default="", namespaces=_ATOM_NS) or "").strip()
        title = " ".join(
            (entry.findtext("a:title", default="", namespaces=_ATOM_NS) or "").split()
        )
        m = _ARXIV_ABS_RE.search(raw_id)
        if m and title:
            out.append((m.group(1), title))
    return out


def _arxiv_query(http: httpx.Client, query: str, attempts: list[dict]) -> list[tuple[str, str]]:
    import xml.etree.ElementTree as ET

    try:
        r = http.get(
            ARXIV_API,
            params={"search_query": query, "max_results": 5},
            timeout=DEFAULT_TIMEOUT,
        )
    except httpx.HTTPError as e:
        attempts.append({"source": "arxiv-search", "error": f"http:{type(e).__name__}"})
        return []
    if r.status_code != 200:
        attempts.append({"source": "arxiv-search", "http_status": r.status_code})
        return []
    try:
        return _parse_arxiv_feed(r.text)
    except ET.ParseError:
        attempts.append({"source": "arxiv-search", "error": "bad-xml"})
        return []


def _resolve_arxiv_by_search(
    props: dict, http: httpx.Client, attempts: list[dict],
) -> list[PdfCandidate]:
    """Find the paper's arXiv preprint when every other candidate has failed.

    Many journal-plus-preprint papers are freely readable on arXiv even when
    the publisher's own link is broken, but `_resolve_arxiv` only fires when
    `properties.arxiv_id` is already known — which a DOI import never sets.

    Hits are title-guarded at the same threshold the metadata resolver uses,
    so a near-miss can't attach a different paper's PDF. This costs an extra
    round trip, so it runs only after the discovered candidates are exhausted.
    """
    title = (props.get("title") or "").strip()
    doi = (props.get("doi") or "").strip()

    hits: list[tuple[str, str]] = []
    if doi:
        hits.extend(_arxiv_query(http, f'doi:"{doi}"', attempts))
    if title:
        hits.extend(_arxiv_query(http, f'ti:"{title}"', attempts))

    out: list[PdfCandidate] = []
    seen: set[str] = set()
    for arxiv_id, arxiv_title in hits:
        if arxiv_id in seen:
            continue
        seen.add(arxiv_id)
        if title:
            score = int(fuzz.ratio(_norm_title(title), _norm_title(arxiv_title)))
            if score < TITLE_MATCH_THRESHOLD:
                attempts.append({
                    "source": "arxiv-search",
                    "error": "title-mismatch",
                    "score": score,
                    "arxiv_id": arxiv_id,
                    "arxiv_title": arxiv_title,
                })
                continue
        out.append(PdfCandidate(
            url=f"https://arxiv.org/pdf/{arxiv_id}.pdf",
            tier="C", version="preprint", source="arxiv-search",
            license=None, raw={"arxiv_id": arxiv_id, "matched_title": arxiv_title},
        ))
    return out


# ---------- fetch loop --------------------------------------------------


def _looks_like_pdf(blob: bytes, content_type: str | None) -> bool:
    if not blob.startswith(_PDF_MAGIC):
        return False
    if content_type and "html" in content_type.lower():
        return False
    return True


def _download_pdf(
    http: httpx.Client, url: str, *, max_bytes: int, timeout: float,
) -> tuple[bytes | None, dict]:
    """Try one URL. Return `(pdf_bytes_or_None, attempt_record)`."""
    record: dict = {"url": url}
    try:
        with http.stream(
            "GET", url,
            headers={"Accept": "application/pdf,*/*;q=0.5"},
            timeout=timeout, follow_redirects=True,
        ) as resp:
            record["http_status"] = resp.status_code
            ctype = resp.headers.get("content-type")
            if ctype:
                record["content_type"] = ctype
            if resp.status_code != 200:
                return None, record
            chunks: list[bytes] = []
            size = 0
            for chunk in resp.iter_bytes():
                if not chunk:
                    continue
                size += len(chunk)
                if size > max_bytes:
                    record["error"] = f"oversize>{max_bytes}"
                    return None, record
                chunks.append(chunk)
            blob = b"".join(chunks)
    except httpx.HTTPError as e:
        record["error"] = f"http:{type(e).__name__}"
        return None, record

    record["size_bytes"] = len(blob)
    if not blob:
        # A 200 with `content-type: application/pdf` and no body is a broken
        # publisher endpoint, not a document we failed to parse. The two want
        # different fixes, so they get different labels.
        record["error"] = "empty-body"
        return None, record
    if not _looks_like_pdf(blob, ctype):
        record["error"] = "not-a-pdf"
        return None, record
    return blob, record


def fetch_pdf(
    client: Client,
    paper_id: str | UUID,
    *,
    http: httpx.Client | None = None,
    tiers: Iterable[str] | None = None,
    force: bool = False,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int | None = None,
) -> PdfFetchResult:
    """Attempt to download and attach a PDF to `paper_id`.

    Idempotent unless `force=True`: returns `skipped:already_present` if
    the paper already has a `properties.pdf.path` pointing at an existing
    file. Network and resolver errors never raise — they're recorded in
    `candidates_tried` so the caller can surface them.
    """
    paper_id = str(paper_id)
    node = client.get_node(paper_id)
    if node is None or node.get("type") != "paper":
        return PdfFetchResult(status="failed:not-found", paper_id=paper_id)

    props = dict(node.get("properties") or {})
    citekey = props.get("citekey") or paper_id
    pdf_ref = props.get("pdf") or {}
    if not force and pdf_ref.get("path"):
        # Best-effort confirm the file is still on disk; if it's missing,
        # fall through and fetch a replacement.
        try:
            client.get_file(*pdf_ref["path"].split("/", 2))
            return PdfFetchResult(
                status="skipped:already_present",
                paper_id=paper_id, citekey=citekey,
            )
        except ClientError:
            pass

    effective_tiers = _parse_tiers(",".join(tiers or ())) or _env_tiers()
    effective_max = max_bytes if max_bytes is not None else _env_int(
        "ANSA_PDF_FETCH_MAX_BYTES", DEFAULT_MAX_BYTES,
    )

    own_http = http is None
    http = http or httpx.Client(
        timeout=timeout, follow_redirects=True,
        headers={"User-Agent": "ansa-kg/1.0 (+https://github.com/ryan-ressmeyer/ansa-kg)"},
    )
    try:
        candidates, errors = find_candidates(
            props, http=http, tiers=effective_tiers,
        )
        attempts: list[dict] = list(errors)

        winner: PdfCandidate | None = None
        winner_bytes: bytes | None = None
        tried_urls: set[str] = set()

        def _try(cands: list[PdfCandidate]) -> tuple[PdfCandidate | None, bytes | None]:
            for cand in cands:
                key = cand.url.strip().lower()
                if key in tried_urls:
                    continue
                tried_urls.add(key)
                blob, record = _download_pdf(
                    http, cand.url, max_bytes=effective_max, timeout=timeout,
                )
                record["source"] = cand.source
                record["tier"] = cand.tier
                record["version"] = cand.version
                attempts.append(record)
                if blob is not None:
                    return cand, blob
            return None, None

        winner, winner_bytes = _try(candidates)

        # Everything we could discover failed (or there was nothing to try).
        # Before giving up, check whether the paper exists on arXiv — for
        # journal-plus-preprint papers a broken publisher link is common and
        # the preprint is right there.
        fallback: list[PdfCandidate] = []
        if winner is None and "C" in {t.upper() for t in effective_tiers}:
            fallback = _resolve_arxiv_by_search(props, http, attempts)
            winner, winner_bytes = _try(fallback)

        if winner is None or winner_bytes is None:
            return PdfFetchResult(
                status="all_failed" if (candidates or fallback) else "no_candidates",
                paper_id=paper_id, citekey=citekey,
                candidates_tried=attempts,
            )

        # Write to storage and update node properties.
        rel_path = f"{citekey}.pdf"
        client.put_file(
            "papers", "pdfs", rel_path, winner_bytes,
            content_type="application/pdf",
        )
        content_hash = hashlib.sha256(winner_bytes).hexdigest()

        # Reload to avoid stomping concurrent edits.
        node = client.get_node(paper_id)
        props = dict(node.get("properties") or {})
        props["pdf"] = {
            "kind": "file_ref",
            "path": f"papers/pdfs/{rel_path}",
            "content_hash": content_hash,
            "managed_by_plugin": "papers",
            "fetched_from": {
                "source": winner.source,
                "tier": winner.tier,
                "version": winner.version,
                "url": winner.url,
                "license": winner.license,
            },
        }
        raw = dict(props.get("_raw") or {})
        raw["pdf_fetch"] = {
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "winner": winner.source,
            "candidates_tried": attempts,
        }
        props["_raw"] = raw
        client.update_node(paper_id, properties=props)

        # Best-effort sidecar refresh so search / embed have real text.
        text_status: str | None = None
        try:
            from ansa_papers.enrichers import refresh_text
            result = refresh_text(client, paper_id)
            text_status = result.status
        except Exception as e:
            text_status = f"failed:refresh:{type(e).__name__}"

        return PdfFetchResult(
            status="fetched",
            paper_id=paper_id, citekey=citekey,
            candidate=winner,
            candidates_tried=attempts,
            content_hash=content_hash,
            size_bytes=len(winner_bytes),
            text_status=text_status,
        )
    finally:
        if own_http:
            http.close()
