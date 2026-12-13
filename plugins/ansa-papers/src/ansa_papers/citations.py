"""Citation-graph extraction from Crossref reference lists.

Phase F substrate: walk `properties._raw.crossref.reference[]` on a paper,
emit one tentative cite per DOI-bearing entry, then materialize each into
either a real `cites` edge (target paper exists) or a `cite_candidate`
node (target DOI not yet in the graph, resolved later on insert).

No new network calls — this reads what verify/set-doi already cached.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from itertools import batched
from typing import Any

from ansa_core.identifiers import canonical_doi

from ansa_papers.resolution import IDENTIFIER_BATCH_SIZE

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
            target_doi=canonical_doi(str(doi)),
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

    Idempotent on re-run: skips existing `cites` edges and duplicate
    candidates for the same (source_paper, target_doi).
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
    targets_by_doi = _find_papers_by_doi(client, (tc.target_doi for tc in tentative))

    for tc in tentative:
        target_paper_id = targets_by_doi.get(tc.target_doi)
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
    doi = canonical_doi((paper.get("properties") or {}).get("doi"))
    targets = _find_papers_by_doi(client, (doi,))
    if targets.get(doi) != paper["id"]:
        return 0

    candidates = client.query(
        {"type": "cite_candidate", "where": {"target_doi": {"doi_in": [doi]}}}
    )
    resolved, _ = _reconcile_matches(client, candidates, targets)
    return resolved


def reconcile_all_candidates(client) -> dict[str, int]:
    """Walk every `cite_candidate` and try to resolve it.

    Useful as a one-shot operator command after a big import. Returns
    `{resolved, remaining}`.
    """
    candidates = client.query({"type": "cite_candidate", "limit": 1000000})
    targets = _find_papers_by_doi(
        client,
        (canonical_doi(c["properties"].get("target_doi")) for c in candidates),
    )
    resolved, deleted = _reconcile_matches(client, candidates, targets)
    return {"resolved": resolved, "remaining": len(candidates) - deleted}


# ---- helpers -----------------------------------------------------------


def _find_papers_by_doi(client, dois: Iterable[str]) -> dict[str, str]:
    """Return paper UUIDs only for DOIs with an unambiguous match."""
    matches: dict[str, str | None] = {}
    for batch in batched(
        dict.fromkeys(doi for doi in dois if doi), IDENTIFIER_BATCH_SIZE
    ):
        hits = client.query(
            {"type": "paper", "where": {"doi": {"doi_in": batch}}}, fields="doi"
        )
        for paper in hits:
            doi = canonical_doi(paper["properties"]["doi"])
            paper_id = paper["id"]
            matches[doi] = paper_id if matches.get(doi, paper_id) == paper_id else None
    return {doi: paper_id for doi, paper_id in matches.items() if paper_id is not None}


def _reconcile_matches(
    client, candidates: list[dict], targets: dict[str, str]
) -> tuple[int, int]:
    """Materialize matched candidates, then delete them after their edges exist."""
    resolved = deleted = 0
    existing: dict[str, set[str]] = {}
    for candidate in candidates:
        props = candidate["properties"]
        target = targets.get(canonical_doi(props.get("target_doi")))
        if not target:
            continue
        for edge in client.list_edges(source=candidate["id"], type="pending_cite_of"):
            source = edge["target"]
            if source not in existing:
                existing[source] = _existing_cite_targets(client, source)
            if target not in existing[source]:
                client.add_edge(
                    source=source,
                    target=target,
                    type="cites",
                    properties={
                        "ordinal": props.get("ordinal"),
                        "reference_raw": props.get("reference_raw"),
                    },
                    provenance=CITES_PROVENANCE,
                )
                existing[source].add(target)
                resolved += 1
        # Deleting the node cascades removal of pending_cite_of edges.
        deleted += bool(client.delete_node(candidate["id"])["deleted"])
    return resolved, deleted


def _existing_cite_targets(client, paper_id: str) -> set[str]:
    """Targets of outgoing `cites` edges from `paper_id`."""
    edges = client.list_edges(source=paper_id, type="cites")
    return {e["target"] for e in edges}


def _existing_candidate_dois(client, paper_id: str) -> set[str]:
    """DOIs of candidates that already point at `paper_id` via pending_cite_of."""
    neighbors = client.neighbors(
        paper_id, edge_type="pending_cite_of", direction="in", fields="target_doi"
    )
    return {
        doi
        for pair in neighbors
        if (doi := canonical_doi(pair["node"]["properties"].get("target_doi")))
    }
