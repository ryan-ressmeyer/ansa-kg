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


def test_delete_file_roundtrip(graph_with_papers):
    c = make_client(graph_with_papers)
    try:
        c.put_file("papers", "pdfs", "gone.pdf", b"%PDF-fake")
        assert c.head_file("papers", "pdfs", "gone.pdf") is not None

        out = c.delete_file("papers", "pdfs", "gone.pdf")
        assert out["deleted"] is True
        assert c.head_file("papers", "pdfs", "gone.pdf") is None

        # Idempotent: deleting an absent file reports deleted=False, not an error.
        out2 = c.delete_file("papers", "pdfs", "gone.pdf")
        assert out2["deleted"] is False
    finally:
        c.close()


def test_content_type_sniff(graph_with_papers):
    c = make_client(graph_with_papers)
    try:
        out = c.put_file("papers", "ocr", "foo.txt", b"hello")
        assert out["content_type"].startswith("text/plain")
    finally:
        c.close()
