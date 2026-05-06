"""Integration test: bind a real Unix socket and reach it via httpx."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx

from ansa_api.server import _serve


async def test_uds_roundtrip(tmp_path: Path, graph):
    socket = tmp_path / "ansa.sock"
    ready = asyncio.Event()
    server_holder: list = []

    def on_ready(servers):
        server_holder.extend(servers)
        ready.set()

    serve_task = asyncio.create_task(
        _serve(graph=graph, socket=str(socket), on_ready=on_ready)
    )
    try:
        await asyncio.wait_for(ready.wait(), timeout=5.0)
        transport = httpx.AsyncHTTPTransport(uds=str(socket))
        async with httpx.AsyncClient(transport=transport, base_url="http://uds") as c:
            r = await c.get("/api/healthz")
            assert r.status_code == 200
            assert r.json() == {"ok": True}

            r = await c.post("/api/nodes", json={"type": "note"})
            assert r.status_code == 201
            nid = r.json()["id"]
            r = await c.get(f"/api/nodes/{nid}")
            assert r.status_code == 200
    finally:
        for s in server_holder:
            s.should_exit = True
        try:
            await asyncio.wait_for(serve_task, timeout=5.0)
        except asyncio.TimeoutError:
            serve_task.cancel()
