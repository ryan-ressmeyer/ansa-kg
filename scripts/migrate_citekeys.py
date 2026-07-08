#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["httpx"]
# ///
"""One-off migration: rewrite bare citekey references in note bodies to
node links.

Old conventions were a bare backtick citekey (`` `brenner2000synergy` ``) or a
bare bracket (`[brenner2000synergy]`). The canonical form is a markdown node
link `[brenner2000synergy](/nodes/<uuid>)`, which the web renderer turns into a
clickable link to the paper. This script resolves each citekey against the
daemon and rewrites the notes in place.

Only tokens that (a) match a strict citekey shape and (b) resolve to a real
paper are rewritten — anything else (ordinary inline code, typos, non-paper
backticks) is left untouched. Already-linked citekeys are never doubled.

Usage:
    uv run scripts/migrate_citekeys.py --base http://myserver:7327 [--apply]

Without --apply it is a dry run: prints per-note diffs and unresolved keys.
"""

from __future__ import annotations

import re
from typing import Callable

# author(s) + 4-digit year + trailing word, e.g. brenner2000synergy,
# skaggs1993informationtheoretic. Deliberately strict so ordinary inline code
# and prose never match.
CITEKEY_RE = re.compile(r"[a-z]+\d{4}[a-z0-9]+")


# A whole backtick span that is exactly a citekey: `brenner2000synergy`.
_BACKTICK_RE = re.compile(r"`(" + CITEKEY_RE.pattern + r")`")
# A bare bracket citekey NOT already followed by a link target: [key] but not
# [key](...).
_BRACKET_RE = re.compile(r"\[(" + CITEKEY_RE.pattern + r")\](?!\()")


def rewrite_citekeys(
    body: str, resolve: Callable[[str], str | None]
) -> tuple[str, dict]:
    """Return (new_body, report). `resolve(citekey) -> uuid | None`.

    Rewrites backtick and bare-bracket citekeys that resolve to a paper into
    `[citekey](/nodes/<uuid>)`. Unresolved keys are left as-is and reported.
    """
    resolved: set[str] = set()
    unresolved: set[str] = set()

    def repl(match: re.Match) -> str:
        key = match.group(1)
        uuid = resolve(key)
        if uuid is None:
            unresolved.add(key)
            return match.group(0)
        resolved.add(key)
        return f"[{key}](/nodes/{uuid})"

    body = _BACKTICK_RE.sub(repl, body)
    body = _BRACKET_RE.sub(repl, body)
    return body, {"resolved": sorted(resolved), "unresolved": sorted(unresolved)}


def _make_daemon_resolver(client, base: str) -> Callable[[str], str | None]:
    """Memoized citekey → paper-uuid lookup via the query endpoint."""
    cache: dict[str, str | None] = {}

    def resolve(key: str) -> str | None:
        if key in cache:
            return cache[key]
        r = client.post(
            f"{base}/api/query",
            json={"type": "paper", "where": {"citekey": key}, "limit": 1},
        )
        r.raise_for_status()
        rows = r.json()
        cache[key] = rows[0]["id"] if rows else None
        return cache[key]

    return resolve


def main() -> None:
    import argparse

    import httpx

    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://myserver:7327")
    ap.add_argument("--apply", action="store_true", help="write changes (else dry run)")
    args = ap.parse_args()

    with httpx.Client(timeout=30) as client:
        resolve = _make_daemon_resolver(client, args.base)
        notes = client.post(f"{args.base}/api/query", json={"type": "note"}).json()
        print(f"{len(notes)} notes\n")
        changed = 0
        for n in notes:
            note_id = n["id"]
            full = client.get(f"{args.base}/api/notes/{note_id}").json()
            body = full.get("body", "")
            new_body, report = rewrite_citekeys(body, resolve)
            title = (full.get("properties") or {}).get("title", note_id[:8])
            if new_body != body:
                changed += 1
                print(f"• {title} ({note_id})")
                print(f"    resolved: {report['resolved']}")
                if report["unresolved"]:
                    print(f"    UNRESOLVED (left as-is): {report['unresolved']}")
                if args.apply:
                    client.put(
                        f"{args.base}/api/notes/{note_id}", json={"body": new_body}
                    ).raise_for_status()
                    print("    → written")
            elif report["unresolved"]:
                print(f"• {title} ({note_id}) — only unresolved: {report['unresolved']}")
        verb = "written" if args.apply else "would change"
        print(f"\n{changed} note(s) {verb}." + ("" if args.apply else " Re-run with --apply."))


if __name__ == "__main__":
    main()
