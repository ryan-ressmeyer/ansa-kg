# /// script
# requires-python = ">=3.10"
# dependencies = ["pytest"]
# ///
"""Tests for the citekey → node-link migration. Run:
    uv run --with pytest pytest scripts/test_migrate_citekeys.py
"""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "migrate_citekeys", Path(__file__).with_name("migrate_citekeys.py")
)
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)
rewrite_citekeys = mig.rewrite_citekeys

# A resolver that knows two papers.
KNOWN = {
    "brenner2000synergy": "019f3df3-aaaa-0000-0000-000000000001",
    "strong1998entropy": "019f3df3-aaaa-0000-0000-000000000002",
}
resolve = lambda k: KNOWN.get(k)


def test_backtick_citekey_becomes_node_link():
    body = "As shown by `brenner2000synergy`, the metric holds."
    out, _ = rewrite_citekeys(body, resolve)
    assert "[brenner2000synergy](/nodes/019f3df3-aaaa-0000-0000-000000000001)" in out
    assert "`brenner2000synergy`" not in out


def test_bracket_citekey_becomes_node_link():
    body = "see [strong1998entropy] for the estimator"
    out, _ = rewrite_citekeys(body, resolve)
    assert "[strong1998entropy](/nodes/019f3df3-aaaa-0000-0000-000000000002)" in out


def test_existing_node_link_untouched():
    body = "already linked [brenner2000synergy](/nodes/019f3df3-aaaa-0000-0000-000000000001)"
    out, _ = rewrite_citekeys(body, resolve)
    # exactly one link, not a doubled `](/nodes/...)(/nodes/...)`
    assert out == body


def test_unresolved_citekey_left_alone_and_reported():
    body = "mystery `ghost1999nowhere` key"
    out, report = rewrite_citekeys(body, resolve)
    assert out == body
    assert "ghost1999nowhere" in report["unresolved"]


def test_non_citekey_inline_code_untouched():
    body = "the `snake_case` variable and `r(t)` term"
    out, _ = rewrite_citekeys(body, resolve)
    assert out == body


def test_math_is_not_touched():
    body = "rate $r_t$ and $I_{spike}$ stay math"
    out, _ = rewrite_citekeys(body, resolve)
    assert out == body
