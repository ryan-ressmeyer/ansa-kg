# mcfarland-butts-2015

Source PDF: `mcfarland-butts-2015.pdf` (kept locally; gitignored).

## What this case exercises

Nature Communications 2015 paper. Standard DOI happy path: the
PDF carries `10.1038/ncomms9110` in its first-page text and the
extracted title matches Crossref's title for that DOI, so the
title-validation gate (`token_set_ratio ≥ 90`) lets the
crossref-doi branch through.

The `title_candidates` list also includes the decoy `"ARTICLE"`
banner. This case guards against a regression where the title
gate would mistakenly score that decoy first and reject the
correct DOI.

Pinned outcome: `source = crossref-doi`, all five Nature authors
in canonical order.
