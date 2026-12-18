"""
Sprint 5.5A — Safe filesystem abstraction for deterministic scaffolding.

The ``SafeFileWriter`` is the ONLY object in the scaffolding engine that
touches the real filesystem. It is responsible for safely materializing
UTF-8 text files beneath a designated workspace root.

Security guarantees provided by this boundary:

  * **Path traversal protection** — artifact paths must be relative, contain
    no ``.`` or ``..`` segments, no null bytes, no absolute (POSIX or drive)
    prefixes, and no UNC prefixes.
  * **Workspace containment** — after resolution, the destination must remain
    inside the workspace root (a strict, separator-aware prefix test, so a
    sibling like ``workspace2/`` can never be treated as a child of
    ``workspace/``).
  * **Symlink/junction/reparse-point safety** — every existing ancestor of the
    destination (up to and including the workspace root itself) is resolved
    and verified to still lie inside the workspace. A symlink that escapes the
    workspace is rejected.
  * **Overwrite protection** — an existing destination is never silently
    replaced; the write raises ``ExistingArtifactError``.
  * **Atomic writes** — content is first flushed to a sibling temporary file,
    then atomically moved over the destination, so no partially written file is
    ever left at the destination.

No subprocesses, no shell commands, no network calls, and no LLM calls are
ever performed by this module.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.services.scaffolding.errors import (
    ArtifactWriteError,
    ExistingArtifactError,
    UnsafeArtifactPathError,
    UnsafeWorkspaceError,
)


# =====================================================================
# Deterministic file result
# =====================================================================

@dataclass(frozen=True)
class GeneratedFile:
    """
    Deterministic representation of a written artifact.

    ``path`` is a normalized, workspace-relative representation (forward
    slashes, no leading separator) so the result does not expose
    machine-specific absolute host paths. ``content_hash`` is the SHA-256 of
    the exact UTF-8 bytes written. No timestamps are included.
    """
    path: str
    size: int
    content_hash: str

    def as_dict(self) -> dict:
        return {
            "path": self.path,
            "size": self.size,
            "content_hash": self.content_hash,
        }


# =====================================================================
# Pure, filesystem-free path validation helpers
# =====================================================================

_RE_WINDOWS_DRIVE = re.compile(r"^[a-zA-Z]:")


def _has_unsafe_syntax(path: str) -> bool:
    """Reject paths that are structurally unsafe, without touching the disk."""
    if not isinstance(path, str) or not path:
        return True
    if "\x00" in path:
        return True

    normalized = path.replace("\\", "/")

    if normalized.startswith("/"):
        return True
    if normalized.startswith("//"):
        return True
    if _RE_WINDOWS_DRIVE.match(normalized):
        return True

    segments = normalized.split("/")
    if any(seg in (".", "..") for seg in segments):
        return True
    if any(seg.endswith(".") for seg in segments if seg):
        return True
    # Empty interior segments (double slashes) are treated as unsafe.
    if any(seg == "" and (i != 0 and i != len(segments) - 1)
           for i, seg in enumerate(segments)):
        return True

    return False


def _normalized_relative(path: str) -> str:
    """Convert an accepted relative path into a canonical forward-slash form."""
    return path.replace("\\", "/").strip("/")


def _strictly_within(child: Path, parent: Path) -> bool:
    """True when ``child`` is exactly ``parent`` or strictly inside it.

    Uses a separator-aware prefix comparison on resolved absolute paths so the
    sibling-prefix attack (``/generated/app2/`` pretending to be a child of
    ``/generated/app/``) is rejected.
    """
    child_str = str(child.resolve())
    parent_str = str(parent.resolve())
    if child_str == parent_str:
        return True
    prefix = parent_str
    if not prefix.endswith(os.sep):
        prefix += os.sep
    return child_str.startswith(prefix)


def _contains_symlink_segment(virtual_root: Path, parent: Path) -> None:
    """Walk from a parent up toward the workspace root, verifying that no
    existing ancestor is a symlink (or junction) that escapes the workspace.

    Raises ``UnsafeArtifactPathError`` if an escaping symlink is found.
    Missing directories are skipped (they do not exist yet, so they cannot
    redirect the write).
    """
    current: Optional[Path] = parent
    while current is not None:
        if current.exists():
            attempted = Path(os.path.realpath(str(current)))
            if not _strictly_within(attempted, virtual_root):
                raise UnsafeWorkspaceError(
                    "Destination resolves through a symlink or junction that "
                    "escapes the scaffolding workspace."
                )
        if current == virtual_root:
            break
        try:
            current = current.parent
        except (OSError, RuntimeError):
            break


# =====================================================================
# SafeFileWriter
# =====================================================================

class SafeFileWriter:
    """
    Safely materializes UTF-8 text files beneath a designated workspace root.

    The writer performs its own defense-in-depth validation of every relative
    path; it never relies on the caller having validated the path first.

    Raises:
        UnsafeWorkspaceError: the workspace root is unusable.
        UnsafeArtifactPathError: the relative path is structurally unsafe.
        ExistingArtifactError: the destination already exists.
        ArtifactWriteError: the write itself failed.
    """

    def __init__(self, workspace_root: Path | str) -> None:
        workspace = Path(workspace_root)
        sync_parent = workspace.parent.resolve()
        virtual = (sync_parent / workspace.name).resolve()
        self._workspace_root = virtual
        Path(os.path.realpath(str(virtual)))  # pre-compute once (cache)

    @property
    def workspace_root(self) -> str:
        """Absolute resolved path of the workspace, for diagnostics/tests."""
        return str(self._workspace_root)

    # -- Public contract -------------------------------------------------

    def write_text(self, relative_path: str, content: str) -> GeneratedFile:
        """Validate, resolve, contain, and atomically write UTF-8 text."""
        rel_path = self._require_safe_relative_path(relative_path)
        abs_dest = self._resolve_contained_destination(rel_path)
        self._ensure_destination_does_not_exist(abs_dest)

        encoded = content.encode("utf-8")
        parent = abs_dest.parent
        try:
            parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ArtifactWriteError(
                "Failed to create artifact parent directories "
                f"({exc.__class__.__name__})."
            ) from exc

        self._atomic_write_text(abs_dest, encoded)

        return GeneratedFile(
            path=_normalized_relative(rel_path),
            size=len(encoded),
            content_hash=hashlib.sha256(encoded).hexdigest(),
        )

    # -- Internal helpers ------------------------------------------------

    def _require_safe_relative_path(self, relative_path: str) -> str:
        if _has_unsafe_syntax(relative_path):
            raise UnsafeArtifactPathError(
                "Artifact path must be a safe workspace-relative path "
                "(no absolute/prefixed/UNC paths, no '.'/'..' segments, "
                "no null bytes)."
            )
        rel = _normalized_relative(relative_path)
        if not rel:
            raise UnsafeArtifactPathError(
                "Artifact path must not be empty or whitespace-only."
            )
        return rel

    def _resolve_contained_destination(self, rel_path: str) -> Path:
        """Resolve the destination and enforce workspace containment."""
        virtual_root = self._workspace_root

        abs_dest = Path(os.path.join(str(virtual_root), *rel_path.split("/")))

        # Defense in depth: the final resolved path must remain inside.
        resolved = Path(os.path.realpath(str(abs_dest)))
        if not _strictly_within(resolved, virtual_root):
            raise UnsafeArtifactPathError(
                "Artifact destination resolves outside the scaffolding "
                "workspace."
            )

        # Symlink/junction safety for existing ancestors.
        _contains_symlink_segment(virtual_root, abs_dest.parent)
        if abs_dest.exists() and abs_dest.is_symlink():
            raise UnsafeArtifactPathError(
                "Artifact destination is a symbolic link."
            )

        return abs_dest

    @staticmethod
    def _ensure_destination_does_not_exist(abs_dest: Path) -> None:
        if abs_dest.exists():
            raise ExistingArtifactError(
                "Artifact destination already exists; overwriting is not "
                "allowed."
            )

    @staticmethod
    def _atomic_write_text(abs_dest: Path, encoded: bytes) -> None:
        """Write bytes to a sibling temp file, then atomically replace."""
        try:
            fd, tmp_name = tempfile.mkstemp(
                prefix=".scaffold-",
                suffix=".tmp",
                dir=str(abs_dest.parent),
            )
        except OSError as exc:
            raise ArtifactWriteError(
                "Failed to create a temporary artifact file "
                f"({exc.__class__.__name__})."
            ) from exc

        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(str(tmp_path), str(abs_dest))
        except OSError as exc:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            raise ArtifactWriteError(
                "Failed to write artifact content "
                f"({exc.__class__.__name__})."
            ) from exc