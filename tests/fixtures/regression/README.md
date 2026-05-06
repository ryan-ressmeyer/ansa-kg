# Metadata-resolver regression cases

Each subdirectory pins one (PDF → resolved metadata) outcome through
recorded HTTP fixtures. The PDFs themselves live in
`tests/fixtures/papers/` and are gitignored (copyrighted journal
articles); these JSON snapshots are the portable contract.

## Layout

```
<case-name>/
  extraction.json    # ResolverCandidates produced by pdf_meta.extract
  responses.json     # every Crossref / S2 (request, response) recorded
  expected.json      # resolver output the case is pinned to
  notes.md           # what went wrong before, why this case matters
```

## Adding a case

```
uv run python tools/capture_regression_case.py \
    tests/fixtures/papers/<file>.pdf <case-name>
```

Re-run with `--overwrite` after deliberately changing the resolver — the
new `expected.json` becomes the new contract. Edit `notes.md` to
explain the change.

## Running

```
uv run pytest tests/ansa_papers/test_regression.py
```

Cases are parametrized so each one shows up as its own test id.
