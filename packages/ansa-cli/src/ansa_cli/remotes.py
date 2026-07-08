"""Named-remote config for the CLI.

State file: `${XDG_CONFIG_HOME:-~/.config}/ansa/remotes.yaml`.

Shape:

    default: myserver
    remotes:
      myserver: { url: http://myserver:7327 }

The file is optional — a missing file behaves like an empty config.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


class UnknownRemoteError(RuntimeError):
    pass


def remotes_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "ansa" / "remotes.yaml"


def load_remotes() -> dict[str, Any]:
    path = remotes_path()
    if not path.exists():
        return {"default": None, "remotes": {}}
    data = yaml.safe_load(path.read_text()) or {}
    if not isinstance(data, dict):
        return {"default": None, "remotes": {}}
    data.setdefault("default", None)
    remotes = data.get("remotes") or {}
    if not isinstance(remotes, dict):
        remotes = {}
    data["remotes"] = remotes
    return data


def save_remotes(data: dict[str, Any]) -> None:
    path = remotes_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def add_remote(name: str, url: str, *, use: bool = False) -> dict[str, Any]:
    data = load_remotes()
    data["remotes"][name] = {"url": url}
    if use or data.get("default") is None:
        data["default"] = name
    save_remotes(data)
    return data


def remove_remote(name: str) -> dict[str, Any]:
    data = load_remotes()
    if name in data["remotes"]:
        del data["remotes"][name]
    if data.get("default") == name:
        data["default"] = next(iter(data["remotes"]), None)
    save_remotes(data)
    return data


def set_default(name: str) -> dict[str, Any]:
    data = load_remotes()
    if name not in data["remotes"]:
        raise UnknownRemoteError(
            f"unknown remote {name!r} — add it first with `ansa connect add`"
        )
    data["default"] = name
    save_remotes(data)
    return data


def clear_remotes() -> None:
    path = remotes_path()
    if path.exists():
        path.unlink()


def resolve_remote_url(name: str) -> str:
    data = load_remotes()
    entry = data["remotes"].get(name)
    if entry is None:
        raise UnknownRemoteError(
            f"unknown remote {name!r} — see `ansa connect --list`"
        )
    url = entry.get("url") if isinstance(entry, dict) else None
    if not isinstance(url, str) or not url:
        raise UnknownRemoteError(f"remote {name!r} has no url configured")
    return url


def default_remote_name() -> str | None:
    return load_remotes().get("default")
