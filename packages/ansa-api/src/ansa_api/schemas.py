"""Request and response models for the HTTP API.

These are the wire shapes. The core `Node` and `Edge` Pydantic models from
`ansa_core.models` already serialize correctly; we use them directly for
responses. Requests use small dedicated models so clients don't have to send
ids/timestamps the server is going to overwrite anyway.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field


class NodeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str
    properties: dict[str, Any] = Field(default_factory=dict)
    provenance: str = "manual"


class NodeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    properties: dict[str, Any]
    provenance: str | None = None


class EdgeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: UUID
    target: UUID
    type: str
    properties: dict[str, Any] = Field(default_factory=dict)
    provenance: str = "manual"


class DeleteResult(BaseModel):
    deleted: bool


class TypeListResponse(BaseModel):
    nodes: list[str]
    edges: list[str]
    transient_nodes: list[str] = Field(default_factory=list)


class TypeShowResponse(BaseModel):
    name: str
    kind: str
    extends: str | None = None
    fields: dict[str, dict[str, Any]]
    transient: bool = False
    valid_source_types: list[str] | None = None
    valid_target_types: list[str] | None = None


class PluginRecord(BaseModel):
    name: str
    version: str | None = None
    description: str | None = None

    model_config = ConfigDict(extra="allow")


class NeighborItem(BaseModel):
    edge: dict
    node: dict


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str
    type: str | None = None
    limit: int = 50
    authors: list[str] | None = None


class _NodeIdentified(BaseModel):
    """Carries the node's id under both `id` and `node_id`.

    Every other node-ish response keys on `id`; these two historically used
    `node_id` alone, so a script that walked from `node list` to `search` broke
    on the rename. `id` is the one to prefer; `node_id` stays for callers
    already written against it.
    """

    node_id: UUID

    @computed_field  # type: ignore[prop-decorator]
    @property
    def id(self) -> UUID:
        return self.node_id


class SearchHit(_NodeIdentified):
    type: str
    score: float
    snippet: str
    title: str | None = None
    citekey: str | None = None
    year: int | str | None = None


class SimilarRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node_id: UUID
    limit: int = 10
    type: str | None = None


class SimilarHit(_NodeIdentified):
    type: str
    score: float
    title: str | None = None
    citekey: str | None = None
    year: int | str | None = None


class FtsRebuildResult(BaseModel):
    rebuilt: int
