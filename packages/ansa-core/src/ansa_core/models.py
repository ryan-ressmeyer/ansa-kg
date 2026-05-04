from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Union
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ansa_core.ids import new_id


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class FileRef(BaseModel):
    """A reference to a file on disk.

    Path may be absolute or relative to a configured storage root.
    `managed_by_plugin` is set when a plugin's storage policy owns the file.
    """

    model_config = ConfigDict(extra="forbid")
    kind: Literal["file_ref"] = "file_ref"
    path: str
    content_hash: str | None = None
    managed_by_plugin: str | None = None


class NodeRef(BaseModel):
    """A pointer to another node id.

    Edges are still preferred for queryable relationships; this is a
    denormalized convenience for things like "primary author".
    """

    model_config = ConfigDict(extra="forbid")
    kind: Literal["node_ref"] = "node_ref"
    node_id: UUID


class ExternalRef(BaseModel):
    """A pointer to an external identifier (DOI, arXiv id, URL, ...)."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["external_ref"] = "external_ref"
    scheme: str  # "doi", "arxiv", "url", "pmid", ...
    value: str


SpecialProperty = Annotated[
    Union[FileRef, NodeRef, ExternalRef],
    Field(discriminator="kind"),
]


class Node(BaseModel):
    """A node in the graph. Untyped or schema-validated by type."""

    model_config = ConfigDict(extra="forbid")

    id: UUID = Field(default_factory=new_id)
    type: str
    properties: dict[str, Any] = Field(default_factory=dict)
    provenance: str = "manual"
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class Edge(BaseModel):
    """An edge in the graph. Multigraph: (source, target, type) is not unique."""

    model_config = ConfigDict(extra="forbid")

    id: UUID = Field(default_factory=new_id)
    source: UUID
    target: UUID
    type: str
    properties: dict[str, Any] = Field(default_factory=dict)
    provenance: str = "manual"
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
