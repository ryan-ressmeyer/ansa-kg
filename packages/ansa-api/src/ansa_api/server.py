"""Daemon launcher: serves the API on a Unix socket and/or a TCP port.

Both bindings serve the same FastAPI application and share one Graph
singleton. The CLI talks to the daemon over the UDS; remote consumers and
the web UI reach it via the tailnet-bound TCP port.

Implementation: two `uvicorn.Server` instances run concurrently in one event
loop. The Graph is constructed once at startup (via the app's lifespan) so
both servers share it.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any, Callable

import uvicorn

from ansa_api.app import create_app


def default_socket_path() -> str:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return str(Path(runtime) / "ansa" / "ansa.sock")


async def _serve(
    *,
    db_url: str | None = None,
    graph=None,
    socket: str | None = None,
    host: str | None = None,
    port: int = 0,
    log_level: str = "info",
    on_ready: Callable[[list[Any]], None] | None = None,
) -> None:
    if (graph is None) == (db_url is None):
        raise ValueError("_serve: pass exactly one of `graph` or `db_url`")

    app = create_app(graph=graph, db_url=db_url)

    servers: list[uvicorn.Server] = []
    if socket:
        sock_path = Path(socket)
        sock_path.parent.mkdir(parents=True, exist_ok=True)
        if sock_path.exists():
            sock_path.unlink()
        servers.append(
            uvicorn.Server(uvicorn.Config(app=app, uds=str(sock_path), log_level=log_level))
        )
    if host is not None:
        servers.append(
            uvicorn.Server(
                uvicorn.Config(app=app, host=host, port=port, log_level=log_level)
            )
        )
    if not servers:
        raise ValueError("_serve: provide socket and/or host")

    tasks = [asyncio.create_task(s.serve()) for s in servers]

    if on_ready is not None:
        # Wait until every server reports started, then notify the caller.
        async def _notify():
            while not all(s.started for s in servers):
                await asyncio.sleep(0.01)
            on_ready(servers)
        asyncio.create_task(_notify())

    try:
        await asyncio.gather(*tasks)
    finally:
        for s in servers:
            s.should_exit = True
        if socket and Path(socket).exists():
            Path(socket).unlink(missing_ok=True)


def run(
    *,
    db_url: str = "sqlite:///graph.db",
    socket: str | None = None,
    host: str | None = None,
    port: int = 7327,
    log_level: str = "info",
) -> None:
    """Blocking entry point used by `ansa serve`."""
    if socket is None and host is None:
        socket = default_socket_path()

    asyncio.run(
        _serve(
            db_url=db_url,
            socket=socket,
            host=host,
            port=port,
            log_level=log_level,
        )
    )
