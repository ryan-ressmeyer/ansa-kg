"""Storage-root registry for plugin-owned files.

Plugins declare relative root names via `ansa_storage_roots`. The host
resolves writes against `{base_path}/{plugin}/{root}/{path}` and refuses
writes that escape declared roots.

There is **no auth** on the file API; the trust posture matches the rest of
the API surface (tailnet-only). See PLANNING.md §3.
"""

from __future__ import annotations

import mimetypes
import os
from pathlib import Path

from ansa_core.plugins import PluginHost


class StorageError(Exception):
    """Raised on undeclared roots, path traversal, or missing files."""

    def __init__(self, message: str, *, code: str = "invalid"):
        super().__init__(message)
        self.code = code


def default_base_path() -> Path:
    env = os.environ.get("ANSA_STORAGE_ROOT")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".local" / "share" / "ansa" / "storage"


class StorageRoots:
    """Mediates filesystem access for plugin-declared storage roots.

    Construction is cheap; the declared-roots view is read live from the
    PluginHost on every call so there's no staleness between plugin
    registration and storage access.
    """

    def __init__(self, base_path: Path, host: PluginHost):
        self.base_path = Path(base_path)
        self.host = host

    @property
    def declared(self) -> dict[str, set[str]]:
        return {p: set(rs) for p, rs in self.host.storage_roots().items()}

    def _check_declared(self, plugin: str, root: str) -> None:
        decl = self.declared
        if plugin not in decl:
            raise StorageError(
                f"plugin {plugin!r} has no declared storage roots", code="undeclared",
            )
        if root not in decl[plugin]:
            raise StorageError(
                f"plugin {plugin!r} did not declare root {root!r}", code="undeclared",
            )

    def _safe_join(self, plugin: str, root: str, rel_path: str) -> Path:
        if not rel_path or rel_path.strip() == "":
            raise StorageError("empty path", code="invalid")
        # PurePath handles both / and \\. We reject absolute paths and any
        # `..` segment outright; final containment is enforced by resolve().
        candidate = Path(rel_path)
        if candidate.is_absolute():
            raise StorageError("absolute paths are not allowed", code="invalid")
        if any(part in ("..",) for part in candidate.parts):
            raise StorageError("path traversal is not allowed", code="invalid")
        root_dir = (self.base_path / plugin / root).resolve()
        full = (root_dir / candidate).resolve()
        try:
            full.relative_to(root_dir)
        except ValueError:
            raise StorageError(
                "resolved path escapes declared root", code="invalid",
            )
        return full

    def resolve(self, plugin: str, root: str, rel_path: str) -> Path:
        self._check_declared(plugin, root)
        return self._safe_join(plugin, root, rel_path)

    def put(self, plugin: str, root: str, rel_path: str, data: bytes) -> Path:
        full = self.resolve(plugin, root, rel_path)
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(data)
        return full

    def get(self, plugin: str, root: str, rel_path: str) -> Path:
        full = self.resolve(plugin, root, rel_path)
        if not full.is_file():
            raise StorageError(
                f"no file at {plugin}/{root}/{rel_path}", code="missing",
            )
        return full

    def move(
        self, plugin: str, root: str, src_rel: str, dst_rel: str,
        *, overwrite: bool = False,
    ) -> Path:
        """Rename a file within a single (plugin, root). Atomic via os.replace."""
        src = self.resolve(plugin, root, src_rel)
        dst = self.resolve(plugin, root, dst_rel)
        if not src.is_file():
            raise StorageError(
                f"no file at {plugin}/{root}/{src_rel}", code="missing",
            )
        if dst.exists() and not overwrite:
            raise StorageError(
                f"destination already exists: {plugin}/{root}/{dst_rel}",
                code="exists",
            )
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dst)
        return dst

    def delete(
        self, plugin: str, root: str, rel_path: str, *, missing_ok: bool = True,
    ) -> bool:
        """Remove a file within a declared root. Returns True if a file was
        unlinked. Missing files are tolerated when `missing_ok` (the default)."""
        full = self.resolve(plugin, root, rel_path)
        if not full.is_file():
            if missing_ok:
                return False
            raise StorageError(
                f"no file at {plugin}/{root}/{rel_path}", code="missing",
            )
        full.unlink()
        return True

    def iter_files(self, plugin: str, root: str):
        """Yield storage-relative paths of every file under a declared root.

        Paths are returned with the ``{plugin}/{root}/`` prefix so they match
        the form stored in node file_refs. A non-existent root yields nothing.
        """
        self._check_declared(plugin, root)
        root_dir = (self.base_path / plugin / root).resolve()
        if not root_dir.is_dir():
            return
        for path in root_dir.rglob("*"):
            if path.is_file():
                rel = path.relative_to(root_dir).as_posix()
                yield f"{plugin}/{root}/{rel}"

    def head(self, plugin: str, root: str, rel_path: str) -> dict | None:
        try:
            full = self.resolve(plugin, root, rel_path)
        except StorageError:
            raise
        if not full.is_file():
            return None
        ctype, _ = mimetypes.guess_type(str(full))
        return {
            "size": full.stat().st_size,
            "content_type": ctype or "application/octet-stream",
        }

    def guess_content_type(self, rel_path: str) -> str:
        ctype, _ = mimetypes.guess_type(rel_path)
        return ctype or "application/octet-stream"
