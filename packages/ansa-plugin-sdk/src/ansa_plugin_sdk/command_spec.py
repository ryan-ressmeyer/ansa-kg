"""CommandSpec: a JSON-serializable description of a CLI command.

Used by the dynamic remote CLI (Stage A3b). A daemon describes its full
command tree via `ansa_describe_commands` hookimpls; the client fetches
the aggregate spec from `GET /api/commands`, rebuilds Click commands
locally, and dispatches each invocation back to the declared HTTP route.

Design notes:

- Commands describe only command-specific args. The dynamic CLI adds the
  ambient `--remote / --socket / --db / --pretty` options itself.
- Each `Arg` carries a `bind` directing how it's packed into the HTTP
  request (path param / query / JSON body / multipart). `client_only`
  args never hit the wire (used for output formatting, e.g. `--pretty`).
- `Route.response` is `json` (the response body is the stdout payload)
  or `stream` (NDJSON: zero-or-more `info` events to stderr, terminal
  `result` event becomes stdout).
- Output shape is the daemon's contract. The client renders the response
  by pretty-printing JSON; per-command `result_pick` narrows the
  top-level keys if the server returns more than the CLI prints.
- The info-line template uses `str.format(**event)` against each info
  event's dict — server-side authors pick the field names.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ArgBind(BaseModel):
    """Where a CLI arg/option lands on the HTTP wire."""

    model_config = ConfigDict(extra="forbid")

    target: Literal[
        "path_param",
        "query",
        "body",
        "body_yaml_inline",  # arg value is YAML; parsed result becomes the body
        "body_yaml_file",    # arg value is a path to YAML; parsed result becomes the body
        "body_text_file",    # arg value is a path ('-' = stdin); file text -> named body field
        # arg value is JSON/YAML text, '@path', or '-' (stdin); parsed to a
        # mapping and placed in the named body field. For object-valued
        # options like `--props`, which must not reach the server as a string.
        "body_structured",
        "multipart_field",
        "multipart_file_bytes",  # arg value is a filesystem path; read bytes
        "client_only",
    ]
    name: str | None = None  # wire name (defaults to arg name)
    # Wrap the value before sending. "singleton_list" — `--id X` becomes
    # `[X]` so a bulk endpoint can accept a single target via its `ids`
    # field. "negate" — invert a boolean (e.g. a `--full` flag mapping to a
    # `summary` query that defaults true). Default: identity.
    transform: Literal["singleton_list", "negate"] | None = None


class Arg(BaseModel):
    """A CLI argument or option."""

    model_config = ConfigDict(extra="forbid")

    name: str  # python identifier (and default Click decl name)
    is_argument: bool = False  # positional argument vs option
    type: Literal["str", "int", "float", "bool", "path", "choice"] = "str"
    choices: list[str] | None = None
    help: str = ""
    required: bool = False
    multiple: bool = False
    default: Any = None
    show_default: bool = False
    envvar: str | None = None
    is_flag: bool = False  # boolean option without a value
    flag_pair: bool = False  # express --x/--no-x (boolean dual flag)
    cli_name: str | None = None  # override --kebab-case derivation
    bind: ArgBind


class Route(BaseModel):
    """Where this command sends its request."""

    model_config = ConfigDict(extra="forbid")

    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    path: str  # may contain {name} placeholders matching Arg names
    body_style: Literal["json", "multipart", "none"] = "none"
    response: Literal["json", "stream"] = "json"
    # Constants merged into the body (json/multipart). Useful for fixed
    # filters like `type: "paper"` on `paper similar`.
    body_defaults: dict[str, Any] = Field(default_factory=dict)


class Render(BaseModel):
    """How to surface the response."""

    model_config = ConfigDict(extra="forbid")

    info_template: str | None = None  # str.format(**event) for stream `info`
    info_event: str = "info"
    info_dest: Literal["stderr", "stdout", "none"] = "stderr"
    result_pick: list[str] | None = None  # narrow top-level keys
    # When the response is `null` (204 / empty), the dynamic CLI emits
    # `result_empty` verbatim. Default: nothing.
    result_empty: Any = None


class CommandSpec(BaseModel):
    """One leaf command in the CLI tree."""

    model_config = ConfigDict(extra="forbid")

    name: str
    group_path: list[str] = Field(default_factory=list)
    help: str = ""
    short_help: str | None = None
    args: list[Arg] = Field(default_factory=list)
    route: Route
    render: Render = Field(default_factory=Render)


def commands_etag(specs: list[CommandSpec]) -> str:
    """Stable content hash of a list of CommandSpecs.

    Used by `GET /api/commands` so clients can cache by etag and skip
    rebuilding the dynamic CLI when nothing changed.
    """
    import hashlib
    import json

    payload = json.dumps(
        [s.model_dump(mode="json") for s in specs],
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
