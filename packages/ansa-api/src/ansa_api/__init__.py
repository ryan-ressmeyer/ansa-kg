"""ANSA-KG HTTP API.

`create_app(graph)` returns a FastAPI application backed by a `Graph`
singleton. `server.run(...)` starts a uvicorn daemon bound to a Unix socket
and/or a TCP port; both servers serve the same ASGI app.

Plugin and CLI consumers should not import from submodules outside this
package — the public surface is `create_app` and `server.run`.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ansa_api.app import create_app


def __getattr__(name: str):
    # Reading command specs for local or group help needs no FastAPI server.
    if name == "create_app":
        from ansa_api.app import create_app

        return create_app
    raise AttributeError(name)


__all__ = ["create_app"]
