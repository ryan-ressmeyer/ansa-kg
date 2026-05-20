"""Type system: YAML type defs -> dynamic Pydantic validators.

Validation is layered:
  1. Universal node fields (id/type/timestamps/provenance) — already enforced
     by `ansa_core.models.Node`.
  2. Type-declared `required: true` fields — hard errors.
  3. Type-declared optional fields — soft warnings, contribute to a
     0-1 completeness score.
  4. Untyped nodes (type not registered) — pass through, no validation.

Edge types follow the same shape and may also declare
`valid_source_types` / `valid_target_types`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, create_model

from ansa_core.models import Edge, ExternalRef, FileRef, Node, NodeRef


# ---------- field type mapping ------------------------------------------

_PRIMITIVE_TYPES: dict[str, type] = {
    "string": str,
    "integer": int,
    "float": float,
    "boolean": bool,
    "uuid": UUID,
}

_SPECIAL_TYPES: dict[str, type] = {
    "file_ref": FileRef,
    "node_ref": NodeRef,
    "external_ref": ExternalRef,
}


def _resolve_field_type(spec: str) -> Any:
    is_array = spec.endswith("[]")
    base = spec[:-2] if is_array else spec
    if base in _PRIMITIVE_TYPES:
        py = _PRIMITIVE_TYPES[base]
    elif base in _SPECIAL_TYPES:
        py = _SPECIAL_TYPES[base]
    else:
        raise ValueError(f"Unknown field type {spec!r}")
    return list[py] if is_array else py  # type: ignore[valid-type]


# ---------- type definitions -------------------------------------------

@dataclass
class FieldDef:
    name: str
    type_spec: str
    required: bool = False
    unique: bool = False
    managed_by: str | None = None


@dataclass
class TypeDef:
    """A registered node-or-edge type."""

    name: str
    kind: str  # "node" | "edge"
    fields: dict[str, FieldDef]
    extends: str | None = None
    provenance_default: str = "manual"
    completeness_weights: dict[str, float] = field(default_factory=dict)
    # node-only: declares the type as a plugin-internal placeholder (e.g.
    # cite_candidate awaiting reconciliation). UI surfaces hide transient
    # nodes from default views; the data is still queryable.
    transient: bool = False
    # edge-only:
    valid_source_types: list[str] | None = None
    valid_target_types: list[str] | None = None
    # built lazily:
    _required_model: type[BaseModel] | None = None
    _full_model: type[BaseModel] | None = None

    def required_model(self) -> type[BaseModel]:
        if self._required_model is None:
            self._required_model = self._build_model(required_only=True)
        return self._required_model

    def full_model(self) -> type[BaseModel]:
        if self._full_model is None:
            self._full_model = self._build_model(required_only=False)
        return self._full_model

    def _build_model(self, *, required_only: bool) -> type[BaseModel]:
        model_fields: dict[str, Any] = {}
        for fname, fdef in self.fields.items():
            py_type = _resolve_field_type(fdef.type_spec)
            if fdef.required:
                model_fields[fname] = (py_type, ...)
            elif not required_only:
                model_fields[fname] = (py_type | None, None)
        return create_model(  # type: ignore[call-overload]
            f"{self.name}__{'req' if required_only else 'full'}",
            __config__=ConfigDict(extra="allow", arbitrary_types_allowed=True),
            **model_fields,
        )


# ---------- validation result ------------------------------------------

@dataclass
class ValidationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    completeness: float = 1.0


# ---------- YAML loading -----------------------------------------------

def load_type_def(path: str | Path, *, kind: str = "node") -> TypeDef:
    data = yaml.safe_load(Path(path).read_text())
    return parse_type_def(data, kind=kind)


def parse_type_def(data: dict, *, kind: str = "node") -> TypeDef:
    if "type" not in data:
        raise ValueError("type def missing required 'type' key")
    if kind not in ("node", "edge"):
        raise ValueError(f"kind must be node|edge, got {kind!r}")

    fields_in = data.get("fields") or {}
    fields_out: dict[str, FieldDef] = {}
    for fname, fspec in fields_in.items():
        fields_out[fname] = FieldDef(
            name=fname,
            type_spec=fspec["type"],
            required=bool(fspec.get("required", False)),
            unique=bool(fspec.get("unique", False)),
            managed_by=fspec.get("managed_by"),
        )

    completeness = (data.get("completeness") or {}).get("weight") or {}

    return TypeDef(
        name=data["type"],
        kind=kind,
        fields=fields_out,
        extends=data.get("extends"),
        provenance_default=data.get("provenance_default", "manual"),
        completeness_weights=completeness,
        transient=bool(data.get("transient", False)),
        valid_source_types=data.get("valid_source_types"),
        valid_target_types=data.get("valid_target_types"),
    )


# ---------- registry ---------------------------------------------------

class TypeRegistry:
    """Holds registered node and edge types."""

    def __init__(self) -> None:
        self._node_types: dict[str, TypeDef] = {}
        self._edge_types: dict[str, TypeDef] = {}

    def register(self, td: TypeDef) -> None:
        target = self._node_types if td.kind == "node" else self._edge_types
        if td.name in target:
            raise ValueError(f"{td.kind} type {td.name!r} already registered")
        target[td.name] = td

    def get_node_type(self, name: str) -> TypeDef | None:
        return self._node_types.get(name)

    def get_edge_type(self, name: str) -> TypeDef | None:
        return self._edge_types.get(name)

    def node_types(self) -> list[TypeDef]:
        return list(self._node_types.values())

    def edge_types(self) -> list[TypeDef]:
        return list(self._edge_types.values())

    # ---- validation -------------------------------------------------

    def validate_node(self, node: Node) -> ValidationResult:
        td = self._node_types.get(node.type)
        if td is None:
            return ValidationResult(ok=True)  # untyped pass-through
        return _validate(td, node.properties)

    def validate_edge(
        self,
        edge: Edge,
        *,
        source_type: str | None = None,
        target_type: str | None = None,
    ) -> ValidationResult:
        td = self._edge_types.get(edge.type)
        if td is None:
            return ValidationResult(ok=True)
        result = _validate(td, edge.properties)
        if td.valid_source_types and source_type and source_type not in td.valid_source_types:
            result.errors.append(
                f"edge {td.name!r} source type {source_type!r} not in "
                f"{td.valid_source_types!r}"
            )
            result.ok = False
        if td.valid_target_types and target_type and target_type not in td.valid_target_types:
            result.errors.append(
                f"edge {td.name!r} target type {target_type!r} not in "
                f"{td.valid_target_types!r}"
            )
            result.ok = False
        return result


def _validate(td: TypeDef, properties: dict) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []

    # Hard: required fields validate via the required-only Pydantic model.
    try:
        td.required_model().model_validate(properties)
    except ValidationError as e:
        for err in e.errors():
            loc = ".".join(str(x) for x in err["loc"])
            errors.append(f"{loc}: {err['msg']}")

    # Also run the full model to surface type errors on optional fields
    # — these still count as warnings (the data is malformed but the field
    # is not required), unless the user wants strict mode later.
    try:
        td.full_model().model_validate(properties)
    except ValidationError as e:
        for err in e.errors():
            loc = ".".join(str(x) for x in err["loc"])
            msg = f"{loc}: {err['msg']}"
            if msg not in errors:
                warnings.append(msg)

    # Completeness: weighted fraction of fields present.
    completeness = 1.0
    if td.completeness_weights:
        total = sum(td.completeness_weights.values()) or 1.0
        present = sum(
            w for f, w in td.completeness_weights.items()
            if properties.get(f) not in (None, "", [], {})
        )
        completeness = present / total

    # Soft: optional fields missing become warnings (informational).
    for fname, fdef in td.fields.items():
        if fdef.required:
            continue
        if properties.get(fname) in (None, "", [], {}):
            warnings.append(f"{fname}: optional field not set")

    return ValidationResult(
        ok=not errors,
        errors=errors,
        warnings=warnings,
        completeness=completeness,
    )
