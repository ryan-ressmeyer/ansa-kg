"""Citation-graph extraction from Crossref reference lists.

Phase F substrate: walk `properties._raw.crossref.reference[]` on a paper,
emit one tentative cite per DOI-bearing entry, then materialize each into
either a real `cites` edge (target paper exists) or a `cite_candidate`
node (target DOI not yet in the graph, resolved later on insert).

No new network calls — this reads what verify/set-doi already cached.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable
from uuid import UUID


CITES_PROVENANCE = "crossref-references"
CANDIDATE_PROVENANCE = "crossref-references"


@dataclass(frozen=True)
class TentativeCite:
    ordinal: int
    target_doi: str  # lowercased
    raw: dict[str, Any]


@dataclass
class CitesResult:
    paper_id: str
    references_total: int = 0
    references_with_doi: int = 0
    references_without_doi: int = 0
    edges_added: int = 0
    edges_skipped: int = 0  # already existed with same provenance
    candidates_added: int = 0
    candidates_skipped: int = 0  # already existed for this (source, doi)
    resolved_from_candidates: int = 0  # only set by reconcile
    status: str = "ok"

    def as_dict(self) -> dict[str, Any]:
        return {
            "paper_id": self.paper_id,
            "status": self.status,
            "references_total": self.references_total,
            "references_with_doi": self.references_with_doi,
            "references_without_doi": self.references_without_doi,
            "edges_added": self.edges_added,
            "edges_skipped": self.edges_skipped,
            "candidates_added": self.candidates_added,
            "candidates_skipped": self.candidates_skipped,
            "resolved_from_candidates": self.resolved_from_candidates,
        }


def extract_tentative_cites(paper_props: dict[str, Any]) -> list[TentativeCite]:
    """Walk `_raw.crossref.reference[]` and emit DOI-bearing entries.

    Returns a list ordered by reference position (1-indexed `ordinal`).
    Non-DOI entries are silently dropped; counts are reported separately by
    callers via `_count_references`.
    """
    refs = _references(paper_props)
    out: list[TentativeCite] = []
    for i, ref in enumerate(refs, 1):
        doi = (ref or {}).get("DOI")
        if not doi:
            continue
        out.append(TentativeCite(
            ordinal=i,
            target_doi=str(doi).strip().lower(),
            raw=dict(ref),
        ))
    return out


def count_references(paper_props: dict[str, Any]) -> tuple[int, int]:
    """`(with_doi, without_doi)` from `_raw.crossref.reference[]`."""
    refs = _references(paper_props)
    with_doi = sum(1 for r in refs if (r or {}).get("DOI"))
    return with_doi, len(refs) - with_doi


def _references(props: dict[str, Any]) -> list[dict[str, Any]]:
    raw = (props or {}).get("_raw") or {}
    crossref = raw.get("crossref") or {}
    refs = crossref.get("reference") or []
    return [r for r in refs if isinstance(r, dict)]


# ---- materialization ---------------------------------------------------


def materialize_cites(client, paper_id: str) -> CitesResult:
    """Resolve tentative cites for one paper into edges or candidates.

    Idempotent on re-run: skips existing `cites` edges of same provenance,
    skips duplicate candidates for the same (source_paper, target_doi).
    """
    paper = client.get_node(paper_id)
    if paper.get("type") != "paper":
        return CitesResult(paper_id=paper_id, status="not-a-paper")

    props = paper.get("properties") or {}
    tentative = extract_tentative_cites(props)
    with_doi, without_doi = count_references(props)
    res = CitesResult(
        paper_id=paper_id,
        references_total=with_doi + without_doi,
        references_with_doi=with_doi,
        references_without_doi=without_doi,
    )

    if not tentative:
        return res

    # Pre-load existing outgoing `cites` edges so we don't probe per-target.
    existing_targets = _existing_cite_targets(client, paper_id)

    # Pre-load existing cite_candidates sourced from this paper so we don't
    # create duplicate (source_paper, target_doi) candidates.
    existing_candidate_dois = _existing_candidate_dois(client, paper_id)

    for tc in tentative:
        target_paper_id = _find_paper_by_doi(client, tc.target_doi)
        if target_paper_id:
            if target_paper_id in existing_targets:
                res.edges_skipped += 1
                continue
            client.add_edge(
                source=paper_id,
                target=target_paper_id,
                type="cites",
                properties={
                    "ordinal": tc.ordinal,
                    "reference_raw": tc.raw,
                },
                provenance=CITES_PROVENANCE,
            )
            existing_targets.add(target_paper_id)
            res.edges_added += 1
        else:
            if tc.target_doi in existing_candidate_dois:
                res.candidates_skipped += 1
                continue
            cand = client.add_node(
                type="cite_candidate",
                properties={
                    "target_doi": tc.target_doi,
                    "ordinal": tc.ordinal,
                    "reference_raw": tc.raw,
                },
                provenance=CANDIDATE_PROVENANCE,
            )
            client.add_edge(
                source=cand["id"],
                target=paper_id,
                type="pending_cite_of",
                provenance=CANDIDATE_PROVENANCE,
            )
            existing_candidate_dois.add(tc.target_doi)
            res.candidates_added += 1

    return res


def reconcile_candidates_for_paper(client, paper_id: str) -> int:
    """Convert any `cite_candidate`s pointing at this paper's DOI into edges.

    Called after a paper insert / DOI change. Returns number of candidates
    resolved (= real `cites` edges created).
    """
    paper = client.get_node(paper_id)
    if paper.get("type") != "paper":
        return 0
    doi = ((paper.get("properties") or {}).get("doi") or "").strip().lower()
    if not doi:
        return 0

    matches = client.query({"type": "cite_candidate", "where": {"target_doi": doi}})
    resolved = 0
    for cand in matches:
        cand_props = cand.get("properties") or {}
        # Walk pending_cite_of to find the source paper(s) (usually one).
        edges = client.list_edges(source=cand["id"], type="pending_cite_of")
        for e in edges:
            source_paper_id = e["target"]
            # Skip if a same-provenance edge already exists.
            existing = _existing_cite_targets(client, source_paper_id)
            if paper_id not in existing:
                client.add_edge(
                    source=source_paper_id,
                    target=paper_id,
                    type="cites",
                    properties={
                        "ordinal": cand_props.get("ordinal"),
                        "reference_raw": cand_props.get("reference_raw"),
                    },
                    provenance=CITES_PROVENANCE,
                )
                resolved += 1
        # Drop the candidate (cascades pending_cite_of edges via FK).
        client.delete_node(cand["id"])
    return resolved


def reconcile_all_candidates(client) -> dict[str, int]:
    """Walk every `cite_candidate` and try to resolve it.

    Useful as a one-shot operator command after a big import. Returns
    `{resolved, remaining}`.
    """
    resolved = 0
    candidates = client.query({"type": "cite_candidate", "limit": 1000000})
    # Group by target_doi so each DOI lookup happens once.
    by_doi: dict[str, list[dict]] = {}
    for c in candidates:
        doi = ((c.get("properties") or {}).get("target_doi") or "").strip().lower()
        if doi:
            by_doi.setdefault(doi, []).append(c)
    for doi, cands in by_doi.items():
        target_paper_id = _find_paper_by_doi(client, doi)
        if not target_paper_id:
            continue
        for cand in cands:
            cand_props = cand.get("properties") or {}
            edges = client.list_edges(source=cand["id"], type="pending_cite_of")
            for e in edges:
                source_paper_id = e["target"]
                existing = _existing_cite_targets(client, source_paper_id)
                if target_paper_id not in existing:
                    client.add_edge(
                        source=source_paper_id,
                        target=target_paper_id,
                        type="cites",
                        properties={
                            "ordinal": cand_props.get("ordinal"),
                            "reference_raw": cand_props.get("reference_raw"),
                        },
                        provenance=CITES_PROVENANCE,
                    )
                    resolved += 1
            client.delete_node(cand["id"])
    remaining = len(client.query({"type": "cite_candidate", "limit": 1000000}))
    return {"resolved": resolved, "remaining": remaining}


# ---- helpers -----------------------------------------------------------


def _find_paper_by_doi(client, doi: str) -> str | None:
    """Return paper UUID for a DOI, or None. DOIs are stored lowercased."""
    if not doi:
        return None
    hits = client.query({"type": "paper", "where": {"doi": doi}, "limit": 1})
    if hits:
        return hits[0]["id"]
    return None


def _existing_cite_targets(client, paper_id: str) -> set[str]:
    """Targets of outgoing `cites` edges from `paper_id`."""
    edges = client.list_edges(source=paper_id, type="cites")
    return {e["target"] for e in edges}


def _existing_candidate_dois(client, paper_id: str) -> set[str]:
    """DOIs of candidates that already point at `paper_id` via pending_cite_of."""
    edges = client.list_edges(target=paper_id, type="pending_cite_of")
    out: set[str] = set()
    for e in edges:
        cand = client.get_node(e["source"])
        doi = ((cand.get("properties") or {}).get("target_doi") or "").strip().lower()
        if doi:
            out.add(doi)
    return out
