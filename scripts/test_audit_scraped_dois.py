# /// script
# requires-python = ">=3.10"
# dependencies = ["pytest", "rapidfuzz"]
# ///
"""Tests for the scraped-DOI audit. Run:
    uv run --with pytest --with rapidfuzz pytest scripts/test_audit_scraped_dois.py
"""

import importlib.util
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "audit_scraped_dois", Path(__file__).with_name("audit_scraped_dois.py")
)
aud = importlib.util.module_from_spec(_spec)
# Register before exec: `@dataclass` under `from __future__ import annotations`
# resolves field types via sys.modules at class-creation time.
sys.modules["audit_scraped_dois"] = aud
_spec.loader.exec_module(aud)

classify = aud.classify
is_suspect = aud.is_suspect


def test_matching_titles_are_ok():
    verdict = classify(
        stored_title="Receptive fields of single neurones in the cat's striate cortex",
        crossref_title="Receptive fields of single neurones in the cat's striate cortex",
    )
    assert verdict.status == "ok"
    assert verdict.score == 100


def test_unrelated_titles_are_flagged_as_mismatch():
    verdict = classify(
        stored_title="OmniMouse: A Foundation Model of Mouse Visual Cortex",
        crossref_title="Deep learning approaches to predicting neural responses",
    )
    assert verdict.status == "mismatch"
    assert verdict.score < aud.TITLE_MATCH_THRESHOLD


def test_punctuation_and_case_drift_still_matches():
    """PDF-extracted titles drift in case and punctuation; that isn't a mismatch."""
    verdict = classify(
        stored_title="RECEPTIVE FIELDS, BINOCULAR INTERACTION AND FUNCTIONAL ARCHITECTURE",
        crossref_title="Receptive fields, binocular interaction and functional architecture",
    )
    assert verdict.status == "ok"


def test_missing_crossref_record_is_unresolved_not_mismatch():
    verdict = classify(stored_title="Some Paper", crossref_title=None)
    assert verdict.status == "unresolved"


def test_paper_without_doi_is_not_suspect():
    assert not is_suspect({"title": "X"})


def test_user_set_doi_is_not_suspect():
    """A hand-set DOI is authoritative — auditing it would only add noise."""
    assert not is_suspect({"title": "X", "doi": "10.1/a", "doi_source": "user"})


def test_crossref_validated_doi_is_not_suspect():
    assert not is_suspect(
        {"title": "X", "doi": "10.1/a", "doi_source": "crossref-doi"},
    )


def test_unvalidated_scrape_is_suspect():
    assert is_suspect(
        {"title": "X", "doi": "10.1/a", "doi_source": "pdf-front-matter"},
    )


def test_legacy_paper_with_no_doi_source_is_suspect():
    """Papers imported before doi_source existed carry no provenance at all —
    those are exactly the ones the reference-list bug could have poisoned."""
    assert is_suspect({"title": "X", "doi": "10.1/a"})


def test_rate_limited_lookup_is_an_error_not_a_missing_record():
    """A 429 means "ask again later", not "this DOI is bad".

    Conflating them makes a bulk run report dozens of good DOIs as suspect.
    """
    verdict = classify(stored_title="Some Paper", crossref_title=None,
                       lookup="error")
    assert verdict.status == "lookup-failed"


def test_absent_crossref_record_is_unresolved():
    verdict = classify(stored_title="Some Paper", crossref_title=None,
                       lookup="missing")
    assert verdict.status == "unresolved"
