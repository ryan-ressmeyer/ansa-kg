#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["httpx", "rapidfuzz"]
# ///
"""Audit papers whose DOI may have been scraped from the wrong place.

Until the reference-list fix, `pdf_meta.extract` scanned the *whole* document
for DOIs and `import_pdf` adopted the first hit even when the metadata
resolver had just rejected it. A DOI lifted from a bibliography is
confidently wrong, and it silently poisons enrichment, citekey generation,
and dedup — so papers imported through that path are worth re-checking.

For every suspect paper this resolves the stored DOI against Crossref and
compares the returned title to the stored one. Mismatches are reported, never
written: correcting a row is a judgement call, and `ansa paper set-doi --clear`
or `ansa paper set-doi <id> <doi>` is the way to act on the output.

Usage:
    uv run scripts/audit_scraped_dois.py --base http://myserver:7327
    uv run scripts/audit_scraped_dois.py --base http://myserver:7327 --all
    uv run scripts/audit_scraped_dois.py --base http://myserver:7327 --json

`--all` audits every paper with a DOI, including ones a Crossref lookup
already validated. Read-only in every mode.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from rapidfuzz import fuzz

# Same threshold the metadata resolver uses to accept a DOI's title, so this
# audit agrees with the importer about what counts as a match.
TITLE_MATCH_THRESHOLD = 90

# DOI provenance values that mean "something authoritative vouched for this".
# Anything else — including a missing value, which is what pre-`doi_source`
# imports carry — gets audited.
TRUSTED_DOI_SOURCES = frozenset({
    "user",
    "crossref-doi",
    "crossref-title",
    "s2-match",
    "crossref-bib",
    "doi-override",
    "doi-override-crossref",
})

CROSSREF_BASE = "https://api.crossref.org/works"


def _default_ua() -> str:
    email = os.environ.get("ANSA_CONTACT_EMAIL", "").strip()
    contact = f"mailto:{email}" if email else "+https://github.com/ryan-ressmeyer/ansa-kg"
    return f"ansa-kg-audit/0.x ({contact})"


@dataclass
class Verdict:
    status: str  # ok | mismatch | unresolved | lookup-failed
    score: int
    crossref_title: str | None = None


def _norm_title(s: str) -> str:
    return " ".join((s or "").casefold().split()).strip()


def is_suspect(props: dict) -> bool:
    """True when a paper's DOI provenance doesn't rule out a bad scrape."""
    if not props.get("doi"):
        return False
    return props.get("doi_source") not in TRUSTED_DOI_SOURCES


def classify(
    *,
    stored_title: str,
    crossref_title: str | None,
    lookup: str = "missing",
) -> Verdict:
    """Compare a stored title against the one Crossref returns for its DOI.

    `lookup` distinguishes "Crossref has no such record" (`missing`, a real
    signal that the DOI may be wrong) from "the request failed" (`error` —
    a 429 or a timeout, which says nothing about the DOI). Conflating them
    makes a bulk run flag dozens of perfectly good DOIs.
    """
    if not crossref_title:
        if lookup == "error":
            return Verdict(status="lookup-failed", score=0)
        return Verdict(status="unresolved", score=0)
    score = int(fuzz.ratio(_norm_title(stored_title), _norm_title(crossref_title)))
    status = "ok" if score >= TITLE_MATCH_THRESHOLD else "mismatch"
    return Verdict(status=status, score=score, crossref_title=crossref_title)


def _crossref_title(http, doi: str, *, retries: int = 3) -> tuple[str | None, str]:
    """Return `(title, lookup_status)` where status is found|missing|error.

    Crossref rate-limits a bulk sweep, so a non-404 failure is retried with
    a widening backoff before being reported as an error.
    """
    import time

    for attempt in range(retries):
        try:
            r = http.get(
                f"{CROSSREF_BASE}/{doi}",
                headers={"User-Agent": _default_ua(), "Accept": "application/json"},
            )
        except Exception:
            time.sleep(1.0 * (attempt + 1))
            continue
        if r.status_code == 404:
            return None, "missing"
        if r.status_code != 200:
            time.sleep(1.0 * (attempt + 1))
            continue
        try:
            titles = (r.json().get("message") or {}).get("title") or []
        except Exception:
            return None, "error"
        if not titles:
            return None, "missing"
        return (titles[0] or "").strip(), "found"
    return None, "error"


def main() -> None:
    import argparse
    import json
    import time

    import httpx

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", required=True, help="Daemon base URL.")
    ap.add_argument("--all", action="store_true",
                    help="Audit every paper with a DOI, not just suspect ones.")
    ap.add_argument("--json", action="store_true",
                    help="Emit findings as JSON instead of a report.")
    ap.add_argument("--limit", type=int, default=None,
                    help="Stop after N papers (for a quick sample).")
    ap.add_argument("--pause", type=float, default=0.2,
                    help="Seconds between Crossref calls (politeness).")
    args = ap.parse_args()
    pause = args.pause

    base = args.base.rstrip("/")
    findings: list[dict] = []
    with httpx.Client(timeout=30, follow_redirects=True) as http:
        r = http.get(f"{base}/api/nodes", params={"type": "paper", "summary": "true"})
        r.raise_for_status()
        papers = r.json()

        audited = 0
        for node in papers:
            props = node.get("properties") or {}
            if not props.get("doi"):
                continue
            if not args.all and not is_suspect(props):
                continue
            if args.limit is not None and audited >= args.limit:
                break
            audited += 1
            title, lookup = _crossref_title(http, props["doi"])
            verdict = classify(
                stored_title=props.get("title") or "",
                crossref_title=title,
                lookup=lookup,
            )
            # Be a polite bulk client; Crossref throttles hard otherwise.
            time.sleep(pause)
            findings.append({
                "id": node.get("id"),
                "citekey": props.get("citekey"),
                "doi": props.get("doi"),
                "doi_source": props.get("doi_source"),
                "status": verdict.status,
                "score": verdict.score,
                "stored_title": props.get("title"),
                "crossref_title": verdict.crossref_title,
            })

    if args.json:
        print(json.dumps(findings, indent=2))
        return

    total = len(papers)
    mismatches = [f for f in findings if f["status"] == "mismatch"]
    unresolved = [f for f in findings if f["status"] == "unresolved"]
    failed = [f for f in findings if f["status"] == "lookup-failed"]
    ok = len(findings) - len(mismatches) - len(unresolved) - len(failed)
    print(f"{total} paper(s) in the graph; audited {len(findings)} with a DOI.")
    print(f"  ok:            {ok}")
    print(f"  mismatch:      {len(mismatches)}")
    print(f"  unresolved:    {len(unresolved)}")
    print(f"  lookup-failed: {len(failed)}  (transient; re-run to re-check)")

    for f in mismatches:
        print(f"\nMISMATCH  {f['citekey']}  ({f['id']})")
        print(f"  doi:      {f['doi']}  [source: {f['doi_source'] or 'unrecorded'}]")
        print(f"  stored:   {f['stored_title']}")
        print(f"  crossref: {f['crossref_title']}")
        print(f"  score:    {f['score']}")
        print(f"  fix:      ansa paper set-doi {f['id']} --clear")

    if unresolved:
        print("\nUnresolved (Crossref returned no record — may be a bad DOI):")
        for f in unresolved:
            print(f"  {f['citekey']}  {f['doi']}  ({f['id']})")

    if failed:
        print(
            f"\n{len(failed)} lookup(s) failed transiently (rate limit / network) "
            "and say nothing about the DOI. Re-run, optionally with --pause 0.5."
        )

    if not mismatches and not unresolved:
        print("\nNo problems found.")


if __name__ == "__main__":
    main()
