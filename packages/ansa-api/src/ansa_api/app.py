"""FastAPI application factory.

`create_app(graph)` returns an app whose endpoints mirror the CLI: nodes,
edges, query, neighbors, types, plugins. The Graph is held as a singleton on
`app.state.graph`. Tests inject an in-memory Graph via `create_app(graph)`;
production wires up a Graph via `Graph.open(url)` and passes it in.

A lifespan factory (`lifespan_for(url)`) is also exported so the daemon
launcher can defer Graph construction to startup time.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from ansa_core import Graph

from ansa_api.routes import register_routes


def create_app(graph: Graph | None = None, *, db_url: str | None = None) -> FastAPI:
    """Build a FastAPI app.

    Pass `graph` to inject an existing instance (tests, in-process CLI).
    Pass `db_url` to defer construction to lifespan startup (daemon).
    Exactly one must be provided.
    """
    if (graph is None) == (db_url is None):
        raise ValueError("create_app: pass exactly one of `graph` or `db_url`")

    if graph is not None:
        @asynccontextmanager
        async def lifespan(app: FastAPI):
            app.state.graph = graph
            yield
    else:
        @asynccontextmanager
        async def lifespan(app: FastAPI):
            g = Graph.open(db_url)  # type: ignore[arg-type]
            app.state.graph = g
            g.plugins.call_register_routes(app=app)
            yield

    app = FastAPI(title="ansa-kg", version="0.1.0", lifespan=lifespan)
    register_routes(app)
    # When graph is supplied directly (tests, in-process Client) lifespan is
    # often bypassed, so register plugin routes now. Deferred construction
    # via db_url runs the hook from the lifespan above.
    if graph is not None:
        graph.plugins.call_register_routes(app=app)
    _mount_web(app)
    return app


def _mount_web(app: FastAPI) -> None:
    """Mount the SvelteKit build at /, with SPA fallback to index.html.

    Build location is set by the `ANSA_WEB_BUILD` env var; defaults to
    `web/build/` relative to the repo root (development convenience). If the
    directory does not exist (no build run yet), the mount is skipped — API
    routes still work.
    """
    import os

    default = Path(__file__).resolve().parents[4] / "web" / "build"
    build_dir = Path(os.environ.get("ANSA_WEB_BUILD", default))
    if not build_dir.exists():
        return

    app.mount("/_app", StaticFiles(directory=build_dir / "_app"), name="sveltekit-assets")

    @app.get("/", include_in_schema=False)
    def _index():
        return FileResponse(build_dir / "index.html")

    @app.get("/{spa_path:path}", include_in_schema=False)
    def _spa(spa_path: str):
        # Don't shadow plugin /api routes registered in lifespan startup.
        if spa_path == "api" or spa_path.startswith("api/"):
            raise HTTPException(status_code=404)
        candidate = build_dir / spa_path
        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(build_dir / "index.html")


def get_graph_factory(app: FastAPI) -> Callable[[], Graph]:
    """Return a dependency that yields the app's Graph singleton."""

    def _dep() -> Graph:
        return app.state.graph

    return _dep
