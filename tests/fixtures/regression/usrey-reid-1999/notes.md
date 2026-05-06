# usrey-reid-1999

Source PDF: `usrey-reid-1999.pdf` (kept locally; gitignored).

## What this case exercises

**Original bug report (2026-05-06):** this paper imported with no
DOI populated. The PDF (J. Neurophysiol. 1999) does not embed a
DOI string anywhere in its first two pages, so the old importer
had no DOI to surface and never consulted Crossref.

Title extraction is clean — the `title_candidates` list contains
two near-duplicates that differ only in a Unicode `ﬁ` ligature
(`"Specificity..."` vs `"Speciﬁcity..."`). With no DOI candidates,
the resolver enters the crossref-title branch and matches against
`/works?query.bibliographic=...`, which fills in
`10.1152/jn.1999.82.6.3527`.

Pinned outcome: `source = crossref-title`, DOI present. This case
guards the **no-DOI-in-PDF + clean title** path, which is the
common case for older journal articles. If Crossref's title-search
ranking changes or `token_set_ratio` normalization stops
collapsing the `ﬁ` ligature, the score may drop below threshold
and the paper will land back in `pdf-extracted` without a DOI.
