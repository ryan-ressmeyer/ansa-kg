"""Tests for ansa_papers.pdf_fetch — resolvers + fetch loop + import hook."""

from __future__ import annotations

import hashlib

import httpx
import pymupdf
import pytest

from ansa_plugin_sdk.testing import make_client


# ---------- helpers -----------------------------------------------------


def _make_pdf(text: str = "Hello.") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text, fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


def _seed_paper(c, *, doi: str | None = None, arxiv_id: str | None = None,
                citekey: str = "doe2024test", crossref_link: list | None = None):
    props: dict = {"title": "Some Paper", "citekey": citekey}
    if doi:
        props["doi"] = doi
    if arxiv_id:
        props["arxiv_id"] = arxiv_id
    if crossref_link is not None:
        props["_raw"] = {"crossref": {"link": crossref_link}}
    return c.add_node(type="paper", properties=props, provenance="test")


# ---------- resolvers ---------------------------------------------------


def test_resolve_unpaywall_yields_tiered_candidates(monkeypatch):
    from ansa_papers import pdf_fetch as pf

    monkeypatch.setenv("ANSA_UNPAYWALL_EMAIL", "test@example.com")

    payload = {
        "best_oa_location": {
            "url_for_pdf": "https://publisher.example/paper.pdf",
            "version": "publishedVersion",
            "host_type": "publisher",
            "license": "cc-by",
        },
        "oa_locations": [
            {
                "url_for_pdf": "https://repo.example/postprint.pdf",
                "version": "acceptedVersion",
                "host_type": "repository",
            },
            {
                "url_for_pdf": "https://preprint.example/preprint.pdf",
                "version": "submittedVersion",
                "host_type": "repository",
            },
        ],
    }

    def handler(request):
        assert "test@example.com" in str(request.url)
        return httpx.Response(200, json=payload)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    attempts: list[dict] = []
    cands = pf._resolve_unpaywall({"doi": "10.1/x"}, http, attempts)
    http.close()

    tiers = [c.tier for c in cands]
    assert tiers == ["A", "B", "C"]
    assert cands[0].source == "unpaywall"
    assert cands[0].license == "cc-by"


def test_resolve_unpaywall_skips_when_email_missing(monkeypatch):
    from ansa_papers import pdf_fetch as pf

    monkeypatch.delenv("ANSA_UNPAYWALL_EMAIL", raising=False)
    attempts: list[dict] = []
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    cands = pf._resolve_unpaywall({"doi": "10.1/x"}, http, attempts)
    http.close()

    assert cands == []
    assert attempts == [{"source": "unpaywall", "error": "missing ANSA_UNPAYWALL_EMAIL"}]


def test_resolve_crossref_link_filters_to_pdfs():
    from ansa_papers import pdf_fetch as pf

    props = {"_raw": {"crossref": {"link": [
        {"URL": "https://api.example/xml/123",
         "content-type": "application/xml",
         "intended-application": "text-mining"},
        {"URL": "https://publisher.example/full.pdf",
         "content-type": "application/pdf",
         "intended-application": "text-mining"},
        {"URL": "https://publisher.example/abs",
         "content-type": "unspecified",
         "intended-application": "syndication"},
    ]}}}
    cands = pf._resolve_crossref_link(props, http=None, attempts=[])  # http unused
    assert [c.url for c in cands] == ["https://publisher.example/full.pdf"]
    assert cands[0].tier == "A"
    assert cands[0].source == "crossref-link"


def test_pmc_urls_dropped_from_unpaywall(monkeypatch):
    """Unpaywall PMC URLs are unreachable (PoW gate). We drop them at
    resolve time so Europe PMC's authoritative resolver gets a chance."""
    from ansa_papers import pdf_fetch as pf

    monkeypatch.setenv("ANSA_UNPAYWALL_EMAIL", "test@example.com")

    def handler(request):
        url = str(request.url)
        if "api.unpaywall.org" in url:
            return httpx.Response(200, json={
                "best_oa_location": {
                    "url": "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC1393035",
                    "version": "submittedVersion",
                },
                "oa_locations": [{
                    "url": "https://publisher.example/full.pdf",
                    "version": "publishedVersion",
                }],
            })
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    cands, _ = pf.find_candidates({"doi": "10.1/x"}, http=http)
    http.close()

    # PMC candidate dropped; the publisher one survives.
    assert [c.url for c in cands] == ["https://publisher.example/full.pdf"]


def test_should_skip_url_recognizes_pmc_variants():
    from ansa_papers import pdf_fetch as pf

    for skip in [
        "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC1393035",
        "https://www.ncbi.nlm.nih.gov/pmc/articles/1393035",
        "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC1393035/pdf/",
        "https://pmc.ncbi.nlm.nih.gov/articles/PMC1393035/pdf/jphysiol.pdf",
    ]:
        assert pf._should_skip_url(skip), skip

    for keep in [
        "https://arxiv.org/pdf/2406.01234.pdf",
        "https://publisher.example/full.pdf",
        "https://europepmc.org/articles/PMC123?pdf=render",
        "https://www.ncbi.nlm.nih.gov/pubmed/123",
    ]:
        assert not pf._should_skip_url(keep), keep


def test_resolve_arxiv_direct_url():
    from ansa_papers import pdf_fetch as pf

    cands = pf._resolve_arxiv({"arxiv_id": "2406.01234"}, http=None, attempts=[])
    assert cands[0].url == "https://arxiv.org/pdf/2406.01234.pdf"
    assert cands[0].tier == "C"


def test_resolve_biorxiv_uses_latest_version():
    from ansa_papers import pdf_fetch as pf

    def handler(request):
        if "biorxiv" in str(request.url):
            return httpx.Response(200, json={"collection": [
                {"version": "1", "type": "new"},
                {"version": "2", "type": "revision"},
            ]})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    cands = pf._resolve_biorxiv(
        {"doi": "10.1101/2024.01.01.000001"}, http, attempts=[],
    )
    http.close()

    assert len(cands) == 1
    assert cands[0].url.endswith("v2.full.pdf")


def test_find_candidates_dedupes_and_sorts(monkeypatch):
    from ansa_papers import pdf_fetch as pf

    monkeypatch.setenv("ANSA_UNPAYWALL_EMAIL", "test@example.com")
    shared = "https://publisher.example/full.pdf"

    def handler(request):
        url = str(request.url)
        if "api.unpaywall.org" in url:
            return httpx.Response(200, json={
                "best_oa_location": {
                    "url_for_pdf": shared,
                    "version": "publishedVersion",
                },
                "oa_locations": [],
            })
        if "api.openalex.org" in url:
            return httpx.Response(200, json={
                "open_access": {"is_oa": True},
                "primary_location": {
                    "pdf_url": shared,
                    "version": "publishedVersion",
                },
                "locations": [],
            })
        if "europepmc" in url:
            return httpx.Response(200, json={"resultList": {"result": []}})
        if "biorxiv" in url or "medrxiv" in url:
            return httpx.Response(404)
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    props = {"doi": "10.1/x", "_raw": {"crossref": {"link": [
        {"URL": shared, "content-type": "application/pdf",
         "intended-application": "text-mining"},
    ]}}}
    cands, errors = pf.find_candidates(props, http=http)
    http.close()

    # One survivor; crossref-link wins (lowest source priority).
    assert len(cands) == 1
    assert cands[0].source == "crossref-link"


# ---------- fetch loop --------------------------------------------------


def test_fetch_pdf_skips_when_already_present(graph_with_papers):
    from ansa_papers import pdf_fetch as pf

    c = make_client(graph_with_papers)
    pdf = _make_pdf("preseeded")
    p = c.add_node(type="paper", properties={
        "title": "X", "citekey": "x2024test",
        "pdf": {"kind": "file_ref", "path": "papers/pdfs/x2024test.pdf",
                "content_hash": hashlib.sha256(pdf).hexdigest(),
                "managed_by_plugin": "papers"},
    }, provenance="test")
    c.put_file("papers", "pdfs", "x2024test.pdf", pdf)

    http = httpx.Client(transport=httpx.MockTransport(
        lambda r: pytest.fail("no http expected")))
    res = pf.fetch_pdf(c, p["id"], http=http)
    http.close()
    assert res.status == "skipped:already_present"


# `--tiers a,b` arrives as one comma-joined, lower-case item from the remote
# CLI's repeatable flag; it must mean tiers A and B, not a tier named "A,B".
@pytest.mark.parametrize("tiers", [None, ["a,b"]])
def test_fetch_pdf_writes_winner_and_refreshes_text(graph_with_papers, monkeypatch, tiers):
    from ansa_papers import pdf_fetch as pf

    monkeypatch.setenv("ANSA_UNPAYWALL_EMAIL", "test@example.com")
    c = make_client(graph_with_papers)
    p = _seed_paper(c, doi="10.1/x", citekey="doe2024test")
    pdf_bytes = _make_pdf("the real published version")

    def handler(request):
        url = str(request.url)
        if "api.unpaywall.org" in url:
            return httpx.Response(200, json={
                "best_oa_location": {
                    "url_for_pdf": "https://publisher.example/paper.pdf",
                    "version": "publishedVersion",
                    "host_type": "publisher",
                    "license": "cc-by",
                },
                "oa_locations": [],
            })
        if "api.openalex.org" in url:
            return httpx.Response(200, json={"open_access": {"is_oa": False}})
        if "europepmc" in url:
            return httpx.Response(200, json={"resultList": {"result": []}})
        if "biorxiv" in url or "medrxiv" in url:
            return httpx.Response(404)
        if "publisher.example" in url:
            return httpx.Response(200, content=pdf_bytes,
                                  headers={"content-type": "application/pdf"})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    res = pf.fetch_pdf(c, p["id"], http=http, tiers=tiers)
    http.close()

    assert res.status == "fetched"
    assert res.candidate.source == "unpaywall"
    assert res.content_hash == hashlib.sha256(pdf_bytes).hexdigest()
    assert res.text_status in ("done", "extracted-text")

    node = c.get_node(p["id"])
    pdf_ref = node["properties"]["pdf"]
    assert pdf_ref["path"] == "papers/pdfs/doe2024test.pdf"
    assert pdf_ref["fetched_from"]["source"] == "unpaywall"
    assert pdf_ref["fetched_from"]["tier"] == "A"
    assert pdf_ref["fetched_from"]["license"] == "cc-by"
    raw_log = node["properties"]["_raw"]["pdf_fetch"]
    assert raw_log["winner"] == "unpaywall"
    assert any(a.get("source") == "unpaywall" and a.get("http_status") == 200
               for a in raw_log["candidates_tried"])


def test_fetch_pdf_falls_through_on_html_masquerade(graph_with_papers, monkeypatch):
    """First candidate serves 200 + HTML; second serves a real PDF; second wins."""
    from ansa_papers import pdf_fetch as pf

    monkeypatch.setenv("ANSA_UNPAYWALL_EMAIL", "test@example.com")
    c = make_client(graph_with_papers)
    p = _seed_paper(c, doi="10.1/x", crossref_link=[
        {"URL": "https://publisher.example/paywall.pdf",
         "content-type": "application/pdf",
         "intended-application": "text-mining"},
    ])
    pdf_bytes = _make_pdf("the open access copy")

    def handler(request):
        url = str(request.url)
        if "api.unpaywall.org" in url:
            return httpx.Response(200, json={
                "best_oa_location": {
                    "url_for_pdf": "https://repo.example/postprint.pdf",
                    "version": "acceptedVersion",
                },
                "oa_locations": [],
            })
        if "api.openalex.org" in url or "europepmc" in url:
            return httpx.Response(200, json={"resultList": {"result": []},
                                              "open_access": {"is_oa": False}})
        if "biorxiv" in url or "medrxiv" in url:
            return httpx.Response(404)
        if "publisher.example" in url:
            return httpx.Response(
                200, content=b"<html>please log in</html>",
                headers={"content-type": "text/html"},
            )
        if "repo.example" in url:
            return httpx.Response(200, content=pdf_bytes,
                                  headers={"content-type": "application/pdf"})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    res = pf.fetch_pdf(c, p["id"], http=http)
    http.close()

    assert res.status == "fetched"
    assert res.candidate.source == "unpaywall"
    # First attempt recorded as not-a-pdf.
    failed = [a for a in res.candidates_tried if a.get("error") == "not-a-pdf"]
    assert len(failed) == 1


ARXIV_ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2108.01210v1</id>
    <title>Representation learning for neural population activity</title>
    <summary>A preprint.</summary>
  </entry>
</feed>
"""

ARXIV_ATOM_WRONG_PAPER = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/1234.56789v1</id>
    <title>An entirely different paper about compilers</title>
    <summary>Nope.</summary>
  </entry>
</feed>
"""


def test_zero_byte_pdf_recorded_distinctly_from_parse_failure(graph_with_papers):
    """A 200 + `application/pdf` + empty body is a publisher bug, not a bad parse.

    Modeled on nbdt.scholasticahq.com, which serves exactly this.
    """
    from ansa_papers import pdf_fetch as pf

    http = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(
            200, content=b"", headers={"content-type": "application/pdf"},
        )))
    blob, record = pf._download_pdf(
        http, "https://nbdt.example/paper.pdf", max_bytes=1000, timeout=5,
    )
    http.close()
    assert blob is None
    assert record["error"] == "empty-body"
    assert record["size_bytes"] == 0


def test_fetch_pdf_falls_back_to_arxiv_when_all_candidates_fail(
    graph_with_papers, monkeypatch,
):
    """The NDT case: every tier-A link 200s with an empty body; arXiv has it."""
    from ansa_papers import pdf_fetch as pf

    monkeypatch.delenv("ANSA_UNPAYWALL_EMAIL", raising=False)
    c = make_client(graph_with_papers)
    p = c.add_node(type="paper", properties={
        "title": "Representation learning for neural population activity",
        "citekey": "ye2021representation",
        "doi": "10.51628/001c.27358",
        "_raw": {"crossref": {"link": [
            {"URL": "https://nbdt.example/paper.pdf",
             "content-type": "application/pdf",
             "intended-application": "text-mining"},
        ]}},
    }, provenance="test")
    pdf_bytes = _make_pdf("the arxiv copy")

    def handler(request):
        url = str(request.url)
        if "nbdt.example" in url:
            return httpx.Response(
                200, content=b"", headers={"content-type": "application/pdf"},
            )
        if "export.arxiv.org" in url:
            return httpx.Response(200, text=ARXIV_ATOM)
        if "arxiv.org/pdf" in url:
            return httpx.Response(200, content=pdf_bytes,
                                  headers={"content-type": "application/pdf"})
        if "api.openalex.org" in url or "europepmc" in url:
            return httpx.Response(200, json={"resultList": {"result": []},
                                             "open_access": {"is_oa": False}})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    res = pf.fetch_pdf(c, p["id"], http=http)
    http.close()

    assert res.status == "fetched", res.candidates_tried
    assert res.candidate.source == "arxiv-search"
    assert "2108.01210" in res.candidate.url
    assert any(a.get("error") == "empty-body" for a in res.candidates_tried)


def test_arxiv_fallback_rejects_title_mismatch(graph_with_papers, monkeypatch):
    """A wrong-paper hit must not be attached — same guard as DOI adoption."""
    from ansa_papers import pdf_fetch as pf

    monkeypatch.delenv("ANSA_UNPAYWALL_EMAIL", raising=False)
    c = make_client(graph_with_papers)
    p = c.add_node(type="paper", properties={
        "title": "Representation learning for neural population activity",
        "citekey": "ye2021representation",
        "doi": "10.51628/001c.27358",
    }, provenance="test")

    def handler(request):
        url = str(request.url)
        if "export.arxiv.org" in url:
            return httpx.Response(200, text=ARXIV_ATOM_WRONG_PAPER)
        if "api.openalex.org" in url or "europepmc" in url:
            return httpx.Response(200, json={"resultList": {"result": []},
                                             "open_access": {"is_oa": False}})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    res = pf.fetch_pdf(c, p["id"], http=http)
    http.close()
    assert res.status != "fetched"


def test_fetch_pdf_no_candidates_when_doi_absent(graph_with_papers):
    from ansa_papers import pdf_fetch as pf

    c = make_client(graph_with_papers)
    p = c.add_node(type="paper", properties={
        "title": "X", "citekey": "x2024none",
    }, provenance="test")

    http = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(404)))
    res = pf.fetch_pdf(c, p["id"], http=http)
    http.close()
    assert res.status == "no_candidates"


def test_fetch_pdf_oversize_aborts(graph_with_papers, monkeypatch):
    from ansa_papers import pdf_fetch as pf

    monkeypatch.setenv("ANSA_UNPAYWALL_EMAIL", "test@example.com")
    c = make_client(graph_with_papers)
    p = _seed_paper(c, doi="10.1/x")
    big = b"%PDF-1.4\n" + b"x" * (5 * 1024)  # 5KB PDF, cap at 1KB

    def handler(request):
        url = str(request.url)
        if "api.unpaywall.org" in url:
            return httpx.Response(200, json={
                "best_oa_location": {
                    "url_for_pdf": "https://publisher.example/big.pdf",
                    "version": "publishedVersion",
                },
                "oa_locations": [],
            })
        if "api.openalex.org" in url or "europepmc" in url:
            return httpx.Response(200, json={"resultList": {"result": []},
                                              "open_access": {"is_oa": False}})
        if "biorxiv" in url or "medrxiv" in url:
            return httpx.Response(404)
        if "publisher.example" in url:
            return httpx.Response(200, content=big,
                                  headers={"content-type": "application/pdf"})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    res = pf.fetch_pdf(c, p["id"], http=http, max_bytes=1024)
    http.close()
    assert res.status == "all_failed"
    assert any("oversize" in a.get("error", "") for a in res.candidates_tried)


# ---------- import hook -------------------------------------------------


def test_import_doi_auto_fetches_pdf(graph_with_papers, monkeypatch):
    """End-to-end: import_doi with fetch_pdf=True downloads + stores a PDF."""
    from ansa_papers import importers, pdf_fetch as pf

    monkeypatch.setenv("ANSA_PDF_FETCH", "1")
    monkeypatch.setenv("ANSA_UNPAYWALL_EMAIL", "test@example.com")
    c = make_client(graph_with_papers)
    pdf_bytes = _make_pdf("the published version")

    crossref_msg = {
        "DOI": "10.1/y",
        "title": ["A Test Paper"],
        "issued": {"date-parts": [[2024]]},
        "author": [{"family": "Doe", "given": "J"}],
        "type": "journal-article",
    }

    def handler(request):
        url = str(request.url)
        if "api.crossref.org/works/10.1/y" in url:
            return httpx.Response(200, json={"message": crossref_msg})
        if "api.unpaywall.org" in url:
            return httpx.Response(200, json={
                "best_oa_location": {
                    "url_for_pdf": "https://publisher.example/full.pdf",
                    "version": "publishedVersion",
                },
                "oa_locations": [],
            })
        if "api.openalex.org" in url or "europepmc" in url:
            return httpx.Response(200, json={"resultList": {"result": []},
                                              "open_access": {"is_oa": False}})
        if "biorxiv" in url or "medrxiv" in url:
            return httpx.Response(404)
        if "publisher.example" in url:
            return httpx.Response(200, content=pdf_bytes,
                                  headers={"content-type": "application/pdf"})
        return httpx.Response(404)

    # Patch the fetch loop's httpx.Client (it constructs its own).
    _orig_client = httpx.Client
    monkeypatch.setattr(
        pf.httpx, "Client",
        lambda *a, **kw: _orig_client(transport=httpx.MockTransport(handler)),
    )

    http = httpx.Client(transport=httpx.MockTransport(handler))
    summary = importers.import_doi(c, "10.1/y", http=http, fetch_pdf=True)
    http.close()

    assert summary.papers_added == 1
    pid = summary.paper_ids[0]
    node = c.get_node(pid)
    assert node["properties"]["pdf"]["path"].startswith("papers/pdfs/")
    assert summary.pdf_fetch["status"] == "fetched"


def test_import_doi_respects_fetch_pdf_false(graph_with_papers, monkeypatch):
    """Explicit fetch_pdf=False overrides the env flag."""
    from ansa_papers import importers

    monkeypatch.setenv("ANSA_PDF_FETCH", "1")
    monkeypatch.setenv("ANSA_UNPAYWALL_EMAIL", "test@example.com")
    c = make_client(graph_with_papers)

    crossref_msg = {
        "DOI": "10.1/z",
        "title": ["Skip Fetch"],
        "issued": {"date-parts": [[2024]]},
        "author": [{"family": "Doe", "given": "J"}],
        "type": "journal-article",
    }

    def handler(request):
        url = str(request.url)
        if "api.crossref.org" in url:
            return httpx.Response(200, json={"message": crossref_msg})
        pytest.fail(f"unexpected request: {url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    summary = importers.import_doi(c, "10.1/z", http=http, fetch_pdf=False)
    http.close()

    assert summary.pdf_fetch is None
    pid = summary.paper_ids[0]
    node = c.get_node(pid)
    assert "pdf" not in node["properties"]
