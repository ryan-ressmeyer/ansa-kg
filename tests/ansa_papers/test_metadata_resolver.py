"""Tests for ansa_papers.metadata_resolver.

All HTTP is faked via ``httpx.MockTransport``; the rate limiter is
neutralized by patching ``S2_MIN_INTERVAL``. The S2_API_KEY env var is
deliberately left unset for most tests so we don't accidentally send a
real key during CI.
"""

from __future__ import annotations

import httpx
import pymupdf
import pytest

from ansa_papers import metadata_resolver as mr
from ansa_papers.metadata_resolver import (
    ResolverCandidates,
    resolve,
    verify_paper,
)
from ansa_plugin_sdk.testing import make_client


CR_TITLE = "Receptive fields, binocular interaction and functional architecture"
CR_DOI = "10.1113/jphysiol.1962.sp006837"
CR_PAYLOAD = {
    "message": {
        "DOI": CR_DOI,
        "title": [CR_TITLE],
        "issued": {"date-parts": [[1962]]},
        "container-title": ["The Journal of Physiology"],
        "abstract": "<p>The receptive fields of cells in the cat striate cortex...</p>",
        "author": [
            {"family": "Hubel", "given": "D. H."},
            {"family": "Wiesel", "given": "T. N."},
        ],
    }
}


@pytest.fixture(autouse=True)
def _no_s2_sleep(monkeypatch):
    monkeypatch.setattr(mr, "S2_MIN_INTERVAL", 0.0)
    monkeypatch.setattr(mr._s2_limiter, "min_interval", 0.0)
    monkeypatch.delenv("S2_API_KEY", raising=False)


def _mock_client(handler) -> httpx.Client:
    return httpx.Client(
        transport=httpx.MockTransport(handler),
        timeout=5,
        follow_redirects=True,
    )


def _build_old_apa_matin_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((72, 52), "VOL. 81, No. 12", fontsize=9)
    page.insert_text((200, 75), "Psychological", fontsize=27)
    page.insert_text((345, 75), "Bulletin", fontsize=28)
    page.insert_text(
        (120, 116),
        "Copyright © 1974 by the American Psychological Association, Inc.",
        fontsize=7,
    )
    page.insert_text((160, 145), "SACCADIC SUPPRESSION:", fontsize=12)
    page.insert_text((158, 163), "A REVIEW AND AN ANALYSIS", fontsize=10.5)
    page.insert_text((230, 187), "ETHEL MATIN", fontsize=8.8)
    page.insert_text((220, 203), "Columbia University", fontsize=8.5)
    page.insert_text(
        (72, 230),
        "The history of saccadic suppression is reviewed and the suggested causes",
        fontsize=8.5,
    )
    data = doc.tobytes()
    doc.close()
    return data


# ---------- resolver: DOI happy path ------------------------------------


def test_resolve_doi_match_with_title_check():
    """DOI candidate + title that matches Crossref's title -> wins."""

    def handler(req):
        if req.url.path.endswith(f"/works/{CR_DOI}"):
            return httpx.Response(200, json=CR_PAYLOAD)
        return httpx.Response(404)

    cands = ResolverCandidates(
        title_candidates=[CR_TITLE],
        doi_candidates=[CR_DOI],
    )
    with _mock_client(handler) as http:
        resolved = resolve(cands, http=http)

    assert resolved is not None
    assert resolved.source == "crossref-doi"
    assert resolved.doi == CR_DOI
    assert resolved.title == CR_TITLE
    assert "Hubel, D. H." in resolved.authors


def test_resolve_doi_rejected_when_title_mismatches():
    """DOI from a citation grabs an unrelated paper -> reject; fall through."""

    def handler(req):
        # DOI lookup returns CR_PAYLOAD (some paper).
        if req.url.path.endswith(f"/works/{CR_DOI}"):
            return httpx.Response(200, json=CR_PAYLOAD)
        # Title search returns no items (we'll exercise the miss path).
        if req.url.path.endswith("/works"):
            return httpx.Response(200, json={"message": {"items": []}})
        return httpx.Response(404)

    cands = ResolverCandidates(
        title_candidates=["A Completely Different Paper About Cats"],
        doi_candidates=[CR_DOI],
    )
    with _mock_client(handler) as http:
        resolved = resolve(cands, http=http, use_s2=False)

    assert resolved is None


def test_resolve_doi_rejects_non_paper_crossref_type():
    """A dataset DOI must not verify a paper even when titles match."""
    dataset_payload = {
        "message": {
            "DOI": "10.31905/d808b830",
            "title": ["ISC Bulletin"],
            "issued": {"date-parts": [[None]]},
            "container-title": ["ISC Bulletin"],
            "type": "dataset",
        }
    }

    def handler(req):
        if req.url.path.endswith("/works/10.31905/d808b830"):
            return httpx.Response(200, json=dataset_payload)
        if req.url.path.endswith("/works"):
            return httpx.Response(200, json={"message": {"items": []}})
        return httpx.Response(404)

    cands = ResolverCandidates(
        title_candidates=["ISC Bulletin"],
        doi_candidates=["10.31905/d808b830"],
    )
    with _mock_client(handler) as http:
        resolved = resolve(cands, http=http, use_s2=False)

    assert resolved is None


# ---------- resolver: title search fallback -----------------------------


def test_resolve_crossref_title_search():
    """No DOI candidate; title search picks the best Crossref hit."""

    def handler(req):
        if req.url.path.endswith("/works"):
            return httpx.Response(200, json={
                "message": {
                    "items": [
                        {  # decoy
                            "DOI": "10.0/decoy",
                            "title": ["Some Unrelated Title About Mice"],
                            "issued": {"date-parts": [[2001]]},
                            "author": [],
                        },
                        CR_PAYLOAD["message"],
                    ]
                }
            })
        return httpx.Response(404)

    cands = ResolverCandidates(title_candidates=[CR_TITLE])
    with _mock_client(handler) as http:
        resolved = resolve(cands, http=http, use_s2=False)

    assert resolved is not None
    assert resolved.source == "crossref-title"
    assert resolved.doi == CR_DOI
    assert resolved.score and resolved.score >= 90


def test_resolve_crossref_title_search_matches_case_and_punctuation_drift():
    """Uppercase PDF titles should match sentence-case Crossref records."""
    matin_payload = {
        "DOI": "10.1037/h0037368",
        "title": ["Saccadic suppression: A review and an analysis."],
        "issued": {"date-parts": [[1974]]},
        "container-title": ["Psychological Bulletin"],
        "author": [{"family": "Matin", "given": "Ethel"}],
        "type": "journal-article",
    }

    def handler(req):
        if req.url.path.endswith("/works"):
            return httpx.Response(200, json={"message": {"items": [matin_payload]}})
        return httpx.Response(404)

    cands = ResolverCandidates(
        title_candidates=["SACCADIC SUPPRESSION: A REVIEW AND AN ANALYSIS"],
    )
    with _mock_client(handler) as http:
        resolved = resolve(cands, http=http, use_s2=False)

    assert resolved is not None
    assert resolved.source == "crossref-title"
    assert resolved.doi == "10.1037/h0037368"


def test_resolve_crossref_title_search_rejects_short_subset_dataset_match():
    """A masthead fragment like "Bulletin" must not accept "ISC Bulletin"."""
    isc_payload = {
        "DOI": "10.31905/d808b830",
        "title": ["ISC Bulletin"],
        "issued": {"date-parts": [[None]]},
        "container-title": ["ISC Bulletin"],
        "author": [],
        "type": "dataset",
    }

    def handler(req):
        if req.url.path.endswith("/works"):
            return httpx.Response(200, json={"message": {"items": [isc_payload]}})
        return httpx.Response(404)

    cands = ResolverCandidates(title_candidates=["Bulletin"])
    with _mock_client(handler) as http:
        resolved = resolve(cands, http=http, use_s2=False)

    assert resolved is None


# ---------- resolver: S2 fallback ---------------------------------------


def test_resolve_s2_match_when_crossref_misses():
    """Crossref returns nothing; S2 match endpoint hits."""

    def handler(req):
        host = req.url.host
        if host == "api.crossref.org":
            return httpx.Response(200, json={"message": {"items": []}})
        if host == "api.semanticscholar.org" and "/paper/search/match" in req.url.path:
            return httpx.Response(200, json={"data": [{
                "title": CR_TITLE,
                "authors": [{"name": "D. H. Hubel"}, {"name": "T. N. Wiesel"}],
                "year": 1962,
                "abstract": "Receptive fields...",
                "venue": "J. Physiol.",
                "externalIds": {"DOI": CR_DOI},
            }]})
        return httpx.Response(404)

    cands = ResolverCandidates(title_candidates=[CR_TITLE])
    with _mock_client(handler) as http:
        resolved = resolve(cands, http=http)

    assert resolved is not None
    assert resolved.source == "s2-match"
    assert resolved.doi == CR_DOI


# ---------- resolver: total miss ----------------------------------------


def test_resolve_returns_none_when_nothing_matches():
    def handler(req):
        if req.url.host == "api.crossref.org":
            return httpx.Response(200, json={"message": {"items": []}})
        if req.url.host == "api.semanticscholar.org":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(404)

    cands = ResolverCandidates(
        title_candidates=["Vague Words"],
        first_page_text="some preamble that won't match anything",
    )
    with _mock_client(handler) as http:
        resolved = resolve(cands, http=http)
    assert resolved is None


# ---------- verify_paper: end-to-end backfill ---------------------------


def test_verify_paper_rewrites_props_and_authors(graph_with_papers):
    """A paper imported with bad PDF-extracted metadata gets fixed."""
    g = graph_with_papers
    c = make_client(g)

    # Realistic PDF-import failure: title extraction was wrong, authors
    # weren't extracted at all. With no prior authors the resolver has
    # no signal to gate on, so verify proceeds.
    paper = c.add_node(
        type="paper",
        properties={
            "title": "WRONG TITLE FROM PDF",
            "citekey": "wrong2099wrong",
            "metadata_source": "pdf-extracted",
            "_raw": {"pdf_meta": {"title_candidates": [CR_TITLE]}},
        },
        provenance="pdf-drop",
    )

    def handler(req):
        if req.url.path.endswith("/works"):
            return httpx.Response(200, json={"message": {"items": [CR_PAYLOAD["message"]]}})
        return httpx.Response(404)

    with _mock_client(handler) as http:
        result = verify_paper(c, paper["id"], http=http, use_s2=False)

    assert result.status == "matched"
    assert result.source == "crossref-title"

    refreshed = c.get_node(paper["id"])
    assert refreshed["properties"]["title"] == CR_TITLE
    assert refreshed["properties"]["doi"] == CR_DOI
    assert refreshed["properties"]["metadata_source"] == "crossref-title"
    # Where the DOI came from is recorded so a bad one stays auditable.
    assert refreshed["properties"]["doi_source"] == "crossref-title"

    # Authored_by edges rebuilt to canonical authors.
    edges = c.list_edges(source=paper["id"], type="authored_by")
    author_names = []
    for e in edges:
        a = c.get_node(e["target"])
        author_names.append(a["properties"]["name"])
    assert "Hubel, D. H." in author_names
    assert "Wiesel, T. N." in author_names

    c.close()


def test_verify_paper_skips_already_verified(graph_with_papers):
    g = graph_with_papers
    c = make_client(g)

    paper = c.add_node(
        type="paper",
        properties={
            "title": "Already Verified",
            "citekey": "ok2024ok",
            "metadata_source": "crossref-doi",
        },
        provenance="crossref-import",
    )

    # Resolver should never be called; pass a transport that 500s if hit.
    def handler(req):
        return httpx.Response(500)

    with _mock_client(handler) as http:
        result = verify_paper(c, paper["id"], http=http, use_s2=False)

    assert result.status.startswith("skipped:already-")
    c.close()


def test_verify_paper_dry_run_does_not_write(graph_with_papers):
    g = graph_with_papers
    c = make_client(g)

    paper = c.add_node(
        type="paper",
        properties={
            "title": "Old Title",
            "citekey": "old2000old",
            "metadata_source": "pdf-extracted",
            "_raw": {"pdf_meta": {"title_candidates": [CR_TITLE]}},
        },
        provenance="pdf-drop",
    )

    def handler(req):
        if req.url.path.endswith("/works"):
            return httpx.Response(200, json={"message": {"items": [CR_PAYLOAD["message"]]}})
        return httpx.Response(404)

    with _mock_client(handler) as http:
        result = verify_paper(c, paper["id"], http=http, use_s2=False, dry_run=True)

    assert result.status == "matched"
    assert result.dry_run is True
    refreshed = c.get_node(paper["id"])
    assert refreshed["properties"]["title"] == "Old Title"
    c.close()


def test_verify_paper_reextracts_when_cached_pdf_meta_is_poisoned(graph_with_papers):
    """Legacy cached fragments plus a wrong stored DOI must not self-validate."""
    g = graph_with_papers
    c = make_client(g)
    c.put_file("papers", "pdfs", "anon1974isc.pdf", _build_old_apa_matin_pdf())

    paper = c.add_node(
        type="paper",
        properties={
            "title": "ISC Bulletin",
            "citekey": "anon1974isc",
            "metadata_source": "crossref-title",
            "metadata_score": 100,
            "doi": "10.31905/d808b830",
            "pdf": {
                "kind": "file_ref",
                "path": "papers/pdfs/anon1974isc.pdf",
                "managed_by_plugin": "papers",
            },
            "_raw": {
                "pdf_meta": {
                    "heuristic": {
                        "title": "Bulletin",
                        "title_candidates": [
                            "Bulletin",
                            "Psychological",
                            "SACCADIC SUPPRESSION:",
                        ],
                    }
                }
            },
        },
        provenance="pdf-drop-web",
    )

    matin_payload = {
        "DOI": "10.1037/h0037368",
        "title": ["Saccadic suppression: A review and an analysis."],
        "issued": {"date-parts": [[1974]]},
        "container-title": ["Psychological Bulletin"],
        "author": [{"family": "Matin", "given": "Ethel"}],
        "type": "journal-article",
    }
    isc_payload = {
        "DOI": "10.31905/d808b830",
        "title": ["ISC Bulletin"],
        "issued": {"date-parts": [[None]]},
        "container-title": ["ISC Bulletin"],
        "type": "dataset",
    }

    def handler(req):
        if req.url.path.endswith("/works/10.31905/d808b830"):
            return httpx.Response(200, json={"message": isc_payload})
        if req.url.path.endswith("/works"):
            q = req.url.params.get("query.bibliographic") or ""
            if "A REVIEW AND AN ANALYSIS" in q:
                return httpx.Response(200, json={"message": {"items": [matin_payload]}})
            return httpx.Response(200, json={"message": {"items": []}})
        return httpx.Response(404)

    with _mock_client(handler) as http:
        result = verify_paper(c, paper["id"], http=http, use_s2=False, force=True)

    assert result.status == "matched"
    assert result.source == "crossref-title"
    refreshed = c.get_node(paper["id"])
    assert refreshed["properties"]["title"] == "Saccadic suppression: A review and an analysis."
    assert refreshed["properties"]["doi"] == "10.1037/h0037368"
    c.close()


# ---------- resolver: author-overlap guard (Vaswani regression) --------

# Mineault 2025 chapter "Is Attention All You Need?" — different paper,
# token-set-identical title to Vaswani 2017 "Attention Is All You Need".
MINEAULT_PAYLOAD = {
    "DOI": "10.1007/978-3-031-84300-6_5",
    "title": ["Is Attention All You Need?"],
    "issued": {"date-parts": [[2025]]},
    "container-title": ["Some Springer Volume"],
    "author": [
        {"family": "Mineault", "given": "Patrick"},
        {"family": "Other", "given": "Coauthor"},
    ],
}


def test_title_match_rejected_when_authors_disjoint():
    """Token-set-identical title from a different paper is rejected when
    prior authors share no last name with the resolved record."""

    def handler(req):
        if req.url.path.endswith("/works"):
            return httpx.Response(200, json={"message": {"items": [MINEAULT_PAYLOAD]}})
        if req.url.host == "api.semanticscholar.org":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(404)

    cands = ResolverCandidates(title_candidates=["Attention Is All You Need"])
    prior = ["Vaswani, Ashish", "Shazeer, Noam", "Parmar, Niki"]
    with _mock_client(handler) as http:
        resolved = resolve(cands, http=http, prior_authors=prior)
    assert resolved is None


def test_title_match_accepted_when_authors_overlap():
    """One shared last name is enough to accept the match."""

    def handler(req):
        if req.url.path.endswith("/works"):
            return httpx.Response(200, json={"message": {"items": [MINEAULT_PAYLOAD]}})
        return httpx.Response(404)

    cands = ResolverCandidates(title_candidates=["Is Attention All You Need?"])
    prior = ["Mineault, Patrick"]
    with _mock_client(handler) as http:
        resolved = resolve(cands, http=http, use_s2=False, prior_authors=prior)
    assert resolved is not None
    assert resolved.source == "crossref-title"


def test_title_match_accepted_when_no_prior_authors():
    """Backward compat: empty prior_authors must not gate the match."""

    def handler(req):
        if req.url.path.endswith("/works"):
            return httpx.Response(200, json={"message": {"items": [CR_PAYLOAD["message"]]}})
        return httpx.Response(404)

    cands = ResolverCandidates(title_candidates=[CR_TITLE])
    with _mock_client(handler) as http:
        resolved = resolve(cands, http=http, use_s2=False, prior_authors=None)
    assert resolved is not None
    assert resolved.source == "crossref-title"


def test_doi_match_unaffected_by_author_overlap():
    """DOI is authoritative; author guard applies only to non-DOI paths."""

    def handler(req):
        if req.url.path.endswith(f"/works/{CR_DOI}"):
            return httpx.Response(200, json=CR_PAYLOAD)
        return httpx.Response(404)

    cands = ResolverCandidates(
        title_candidates=[CR_TITLE], doi_candidates=[CR_DOI],
    )
    # Disjoint priors must not block a DOI match.
    with _mock_client(handler) as http:
        resolved = resolve(
            cands, http=http, prior_authors=["Wholly, Different"],
        )
    assert resolved is not None
    assert resolved.source == "crossref-doi"


def test_verify_paper_passes_prior_authors_from_authored_by(graph_with_papers):
    """verify_paper must populate prior_authors from authored_by edges,
    so the resolver can reject false-positive title matches."""
    g = graph_with_papers
    c = make_client(g)

    # Vaswani-shaped paper: arxiv-imported, no metadata_source set.
    paper = c.add_node(
        type="paper",
        properties={
            "title": "Attention Is All You Need",
            "citekey": "vaswani2017attention",
            "year": 2017,
            "arxiv_id": "1706.03762",
        },
        provenance="arxiv-import",
    )
    for pos, name in enumerate(["Vaswani, Ashish", "Shazeer, Noam"]):
        a = c.add_node(type="author", properties={"name": name})
        c.add_edge(
            source=paper["id"], target=a["id"], type="authored_by",
            properties={"position": pos}, provenance="arxiv-import",
        )

    def handler(req):
        # Crossref title-search returns the wrong paper (Mineault 2025).
        if req.url.path.endswith("/works"):
            return httpx.Response(200, json={"message": {"items": [MINEAULT_PAYLOAD]}})
        if req.url.host == "api.semanticscholar.org":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(404)

    with _mock_client(handler) as http:
        # force=True because metadata_source is None (legacy import); we
        # want to exercise the resolver path.
        result = verify_paper(c, paper["id"], http=http, force=True)

    assert result.status == "failed:no-match"
    refreshed = c.get_node(paper["id"])
    # Original metadata preserved.
    assert refreshed["properties"]["title"] == "Attention Is All You Need"
    assert refreshed["properties"]["year"] == 2017
    c.close()
