"""Client.over_http via httpx.MockTransport — no daemon required."""

from __future__ import annotations

import json

import httpx
import pytest

from ansa_cli.client import Client, ClientError


def _ok_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/nodes" and request.method == "GET":
        return httpx.Response(200, json=[{"id": "n1", "type": "note", "properties": {}}])
    if request.url.path == "/api/nodes" and request.method == "POST":
        body = json.loads(request.content.decode())
        return httpx.Response(
            201, json={"id": "n2", "type": body["type"], "properties": body["properties"]},
        )
    if request.url.path == "/api/papers/import" and request.method == "POST":
        # multipart spot-check
        assert request.headers["content-type"].startswith("multipart/form-data")
        return httpx.Response(201, json={"ok": True, "got_multipart": True})
    if request.url.path == "/api/nodes/missing":
        return httpx.Response(404, json={"detail": "node missing not found"})
    return httpx.Response(500, json={"detail": "unhandled"})


def test_over_http_list_nodes():
    client = Client.over_http("http://ansa.test", transport=httpx.MockTransport(_ok_handler))
    try:
        out = client.list_nodes()
        assert out == [{"id": "n1", "type": "note", "properties": {}}]
    finally:
        client.close()


def test_over_http_add_node():
    client = Client.over_http("http://ansa.test", transport=httpx.MockTransport(_ok_handler))
    try:
        out = client.add_node(type="note", properties={"title": "x"})
        assert out["properties"] == {"title": "x"}
    finally:
        client.close()


def test_over_http_404_raises_client_error():
    client = Client.over_http("http://ansa.test", transport=httpx.MockTransport(_ok_handler))
    try:
        with pytest.raises(ClientError) as ei:
            client.get_node("missing")
        assert ei.value.status == 404
    finally:
        client.close()


def test_over_http_multipart_paper_import():
    """Multipart imports must flow over HTTP unchanged."""
    client = Client.over_http("http://ansa.test", transport=httpx.MockTransport(_ok_handler))
    try:
        r = client._backend.request(
            "POST",
            "/api/papers/import",
            files={"pdf": ("paper.pdf", b"%PDF-1.4 fake", "application/pdf")},
        )
        assert r.status_code == 201
        assert r.json() == {"ok": True, "got_multipart": True}
    finally:
        client.close()


def test_over_http_strips_trailing_slash():
    client = Client.over_http("http://ansa.test/", transport=httpx.MockTransport(_ok_handler))
    try:
        # Should still resolve /api/nodes correctly.
        assert client.list_nodes() == [{"id": "n1", "type": "note", "properties": {}}]
    finally:
        client.close()
