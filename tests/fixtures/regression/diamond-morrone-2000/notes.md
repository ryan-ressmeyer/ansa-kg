# diamond-morrone-2000

Source PDF: `diamond-morrone-2000.pdf` (kept locally; gitignored).

## What this case exercises

J. Neurosci. 2000 paper with **no embedded DOI** in the first two
pages. Title extraction is clean (the paper's own title is the
largest font on page 1), so resolution falls through to the
Crossref title-search branch (`/works?query.bibliographic=...`) and
matches.

Pinned outcome:
- `source = crossref-title`
- DOI (`10.1523/jneurosci.20-09-03449.2000`) is **filled in by the
  API**, not extracted from the PDF.

If a future change makes Crossref title search stricter or reorders
title-candidate iteration, this case will regress with `source`
flipping to `s2-match` or `matched=False`.
