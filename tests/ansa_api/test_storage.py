"""Storage HTTP endpoint tests via the in-process Client."""

from __future__ import annotations

from ansa_plugin_sdk.testing import make_client


def test_put_get_head_roundtrip(graph_with_papers):
    c = make_client(graph_with_papers)
    try:
        out = c.put_file("papers", "pdfs", "abc.pdf", b"%PDF-fake")
        assert out["size"] == 9
        assert out["content_type"] == "application/pdf"

        assert c.get_file("papers", "pdfs", "abc.pdf") == b"%PDF-fake"

        info = c.head_file("papers", "pdfs", "abc.pdf")
        assert info["size"] == 9
        assert info["content_type"].startswith("application/pdf")
    finally:
        c.close()


def test_get_missing_returns_404(graph_with_papers):
    c = make_client(graph_with_papers)
    try:
        from ansa_cli.client import ClientError
        try:
            c.get_file("papers", "pdfs", "nope.pdf")
        except ClientError as e:
            assert e.status == 404
        else:
            raise AssertionError("expected 404")
        assert c.head_file("papers", "pdfs", "nope.pdf") is None
    finally:
        c.close()


def test_undeclared_root_returns_404(graph_with_papers):
    from ansa_cli.client import ClientError
    c = make_client(graph_with_papers)
    try:
        try:
            c.put_file("papers", "secrets", "x", b"y")
        except ClientError as e:
            assert e.status == 404
        else:
            raise AssertionError("expected 404")
    finally:
        c.close()


def test_traversal_rejected(graph_with_papers):
    """A `..` segment is blocked.

    httpx and FastAPI both perform RFC 3986 dot-segment normalization on the
    request path before it ever reaches the route handler — so by the time
    `_safe_join` sees it, `..` has typically already collapsed. We assert
    the request fails (any 4xx); the unit-level guard in test_storage.py
    covers the safe_join logic directly.
    """
    from ansa_cli.client import ClientError
    c = make_client(graph_with_papers)
    try:
        try:
            c.put_file("papers", "pdfs", "../etc/passwd", b"x")
        except ClientError as e:
            assert 400 <= e.status < 500
        else:
            raise AssertionError("expected client error")
    finally:
        c.close()


def test_content_type_sniff(graph_with_papers):
    c = make_client(graph_with_papers)
    try:
        out = c.put_file("papers", "ocr", "foo.txt", b"hello")
        assert out["content_type"].startswith("text/plain")
    finally:
        c.close()
