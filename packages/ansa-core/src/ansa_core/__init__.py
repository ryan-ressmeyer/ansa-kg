from typing import TYPE_CHECKING

from ansa_core.models import Edge, Node

if TYPE_CHECKING:
    from ansa_core.graph import Graph


def __getattr__(name: str):
    # CLI plugin discovery needs schemas, not SQLAlchemy and Alembic.
    if name == "Graph":
        from ansa_core.graph import Graph

        return Graph
    raise AttributeError(name)


__all__ = ["Graph", "Node", "Edge"]
