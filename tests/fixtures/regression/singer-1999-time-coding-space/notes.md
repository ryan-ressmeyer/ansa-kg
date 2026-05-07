# singer-1999-time-coding-space

Source PDF: `singer-1999-time-coding-space.pdf` (kept locally; gitignored).

## What this case exercises

PSCRIPT.DRV-era Pergamon/Elsevier PDF. The XMP title slot carries only
the Pergamon Publication Item Identifier (`PII: S0959-4388(99)80026-9`),
not the real title. The first-page heuristic merges the title and
author at the same large font size into one candidate
(`"Time as coding space? Wolf Singer"`), and surfaces body-text
fragments as "authors".

Bug history: before the `_PII_RE` reconstruction, the resolver searched
Crossref with the PII string as the title (no hits) and then with the
glued title-plus-author candidate. Crossref returned the right paper
(Singer, *Curr Opin Neurobiol* 1999) at rank #2, but the post-62fa856
author-overlap guard rejected it because `prior_authors` contained
sentence fragments like `"electrophysiological analysis of synaptic
integration in principle"` whose surnames don't intersect Singer's. The
paper landed with `metadata_source = "pdf-extracted"` and title still
literally `"PII: S0959-4388(99)80026-9"`.

Pinned outcome:

- `source = crossref-doi` — `pdf_meta.extract` now reconstructs
  `10.1016/<pii.lower()>` from any PII it finds in the XMP title or
  body text and pushes it to `doi_candidates`. The DOI branch is
  authoritative, so no author guard runs.
- Single recorded HTTP call: `GET /works/10.1016/s0959-4388(99)80026-9`.
- Resolved title `"Time as coding space?"`, journal
  `"Current Opinion in Neurobiology"`, year `1999`.

If a future change drops the PII regex or stops scanning XMP titles
for PII strings, this case will regress to a no-match (or, if the
resolver still tries title search, an author-guard rejection with
matched=False).
