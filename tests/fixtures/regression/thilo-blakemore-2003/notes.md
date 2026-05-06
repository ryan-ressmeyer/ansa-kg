# thilo-blakemore-2003

Source PDF: `thilo-blakemore-2003.pdf` (kept locally; gitignored).

## What this case exercises

**Original bug report (2026-05-06):** this paper imported with the
title field set to `"BRIEF COMMUNICATIONS"` — the section banner is
in the largest font on page 1, so the single-best title heuristic
picked it over the real title.

`pdf_meta.extract` still surfaces `"BRIEF COMMUNICATIONS"` as the
top-ranked candidate today (it's genuinely the largest font), but
`title_candidates` now also contains `"The site of saccadic
suppression"` from the next font-size group. The PDF carries DOI
`10.1038/nn1171`, so resolution enters the crossref-doi branch.
The title-validation gate scores Crossref's title against *all*
candidates and accepts the match because the second candidate
clears the threshold.

Pinned outcome: `source = crossref-doi`, title `"The site of
saccadic suppression"`. If `pdf_meta` is ever refactored to return
only one title candidate, or the gate is changed to compare against
only the top candidate, this case will regress to `matched=False`
and the paper will fall back to `pdf-extracted` with the wrong
title.
