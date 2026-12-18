"""
Sprint 5.5C — Application Directory Assembly.

Converts a collection of already-rendered logical artifacts into a
deterministic application directory tree. This layer does NOT determine
artifact paths or render content; those responsibilities belong to the
validated ``GenerationSpecification`` and the ``ArtifactRenderer``.

Architecture:

    GenerationSpecification
            ↓
    TemplateArtifactRenderer  →  rendered artifact content
            ↓
    ApplicationDirectoryAssembler
            ↓
    SafeFileWriter
            ↓
    Application Workspace

The assembler has exactly one responsibility: receive validated artifact
paths and rendered content, write them through the ``SafeFileWriter``
security boundary, and return deterministic generated-file metadata.

Security guarantees preserved from Sprint 5.5A:
  * All writes pass through ``SafeFileWriter`` — no bypass is possible.
  * Path traversal, absolute paths, UNC paths, symlink/junction escapes,
    NUL bytes, doubled separators, trailing-dot segments, and workspace
    containment are enforced by the filesystem boundary.
  * No existing file is ever silently overwritten.
  * No pre-existing unrelated file is ever deleted.
  * No destructive workspace cleanup is performed.

Atomicity contract:
  * Pre-rendered artifacts are validated structurally before any write.
  * If any artifact write fails after earlier writes succeeded, the
    exception propagates. The result is never reported as complete success.
  * No destructive rollback is performed — pre-existing user files are
    never deleted as part of failure handling.

Determinism contract:
  * Artifacts are assembled in a deterministic order: by normalized path,
    then by content. Input ordering is irrelevant.
  * Identical inputs always produce identical file trees, sizes, and
    SHA-256 hashes.
  * No timestamps, random values, or environment values influence output.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List, Sequence, Tuple

from app.schemas.generation_specification import GenerationSpecification
from app.services.scaffolding.errors import (
    DuplicateArtifactPathError,
    ScaffoldingError,
    ScaffoldingSpecificationError,
    UnsafeWorkspaceError,
)
from app.services.scaffolding.filesystem import GeneratedFile, SafeFileWriter


# =====================================================================
# Internal rendered artifact representation
# =====================================================================

@dataclass(frozen=True, slots=True)
class _RenderedArtifact:
    """Lightweight representation of a pre-rendered artifact for assembly.

    Only the information required by the assembly layer is retained:
    destination path, rendered content, and an optional code for error
    messages.
    """
    path: str
    content: str
    code: str = ""


# =====================================================================
# ApplicationDirectoryAssembler
# =====================================================================

class ApplicationDirectoryAssembler:
    """
    Assembles pre-rendered artifacts into a deterministic application
    directory tree through the ``SafeFileWriter`` security boundary.

    The assembler does NOT:
      * render content (that is the ``ArtifactRenderer``'s job)
      * determine artifact paths (that is the ``GenerationSpecification``'s job)
      * generate dependencies or manifests
      * install packages or run subprocesses
      * delete pre-existing files or directories
      * create arbitrary directories unrelated to artifact paths

    The assembler DOES:
      * validate specification structure
      * sort artifacts deterministically
      * detect duplicate paths before any write
      * write each artifact through ``SafeFileWriter``
      * create parent directories implied by artifact paths
      * return deterministic ``GeneratedFile`` metadata
    """

    def __init__(self, file_writer: SafeFileWriter | None = None) -> None:
        self._file_writer = file_writer

    @property
    def file_writer(self) -> SafeFileWriter | None:
        return self._file_writer

    # =================================================================
    # Public contract
    # =================================================================

    def assemble_from_specification(
        self,
        specification: GenerationSpecification,
        workspace_root: Path | str,
    ) -> Tuple[GeneratedFile, ...]:
        """Validate a ``GenerationSpecification`` structurally.

        This is a structural-only check — it validates the specification
        and workspace but does not write any files. Returns an empty tuple.

        Raises ``ScaffoldingSpecificationError`` if the specification is
        not structurally valid.
        """
        self._validate_specification_structure(specification)
        self._validate_workspace(workspace_root)
        return ()

    def assemble(
        self,
        workspace_root: Path | str,
        rendered_artifacts: Sequence[Tuple[str, str, str]],
    ) -> Tuple[GeneratedFile, ...]:
        """Assemble pre-rendered artifacts into a workspace directory tree.

        Args:
            workspace_root: Target directory for the application workspace.
            rendered_artifacts: Sequence of ``(path, content, code)`` tuples
                where ``path`` is the workspace-relative destination path,
                ``content`` is the rendered UTF-8 text, and ``code`` is the
                artifact code for error messages.

        Returns:
            A deterministic tuple of ``GeneratedFile`` metadata for every
            successfully written file, sorted by normalized path.

        Raises:
            DuplicateArtifactPathError: Two artifacts resolve to the same
                logical destination path.
            ScaffoldingError: A ``SafeFileWriter`` write operation failed.

        The resulting directory tree contains only directories implied by
        artifact paths. No arbitrary directories are created.
        """
        workspace_root_path = self._validate_workspace(workspace_root)
        self._validate_artifacts(rendered_artifacts)
        writer = self._file_writer or SafeFileWriter(workspace_root_path)

        artifacts = [
            _RenderedArtifact(path=p, content=c, code=co)
            for p, c, co in rendered_artifacts
        ]
        ordered = sorted(artifacts, key=_assembly_sort_key)
        self._preflight_unique_paths(ordered)

        written: List[GeneratedFile] = []
        for artifact in ordered:
            result = writer.write_text(artifact.path, artifact.content)
            written.append(result)

        return tuple(written)

    @staticmethod
    def assembly_order(
        rendered_artifacts: Sequence[Tuple[str, str, str]],
    ) -> List[Tuple[str, str, str]]:
        """Return artifacts sorted in deterministic assembly order.

        Order is by normalized path (forward slashes, stripped), then by
        content. Input ordering is irrelevant.
        """
        def sort_key(item: Tuple[str, str, str]) -> Tuple[str, str]:
            normalized = item[0].replace("\\", "/").strip("/")
            return (normalized, item[1])
        return sorted(rendered_artifacts, key=sort_key)

    # =================================================================
    # Error handling
    # =================================================================

    @staticmethod
    def _raise_assembly_error(detail: str) -> None:
        """Raise a controlled ``ScaffoldingError`` for assembly failures."""
        raise ScaffoldingError(detail)

    # =================================================================
    # Validation
    # =================================================================

    @staticmethod
    def _validate_specification_structure(
        specification: object,
    ) -> None:
        """Defensive structural check on the specification."""
        if not isinstance(specification, GenerationSpecification):
            raise ScaffoldingSpecificationError(
                "Assembly requires a validated GenerationSpecification."
            )
        if specification.artifacts is None:
            raise ScaffoldingSpecificationError(
                "Assembly requires an artifacts collection."
            )

    @staticmethod
    def _validate_workspace(workspace_root: Path | str) -> Path:
        """Validate and return the workspace root path."""
        if not isinstance(workspace_root, (Path, str)) or not workspace_root:
            raise UnsafeWorkspaceError(
                "Assembly requires a non-empty output workspace root."
            )
        try:
            workspace = Path(workspace_root)
        except (TypeError, ValueError, OSError) as exc:
            raise UnsafeWorkspaceError(
                "The output workspace root is not a valid path."
            ) from exc
        if not workspace.as_posix() or workspace.as_posix() in (".", ".."):
            raise UnsafeWorkspaceError(
                "The output workspace root must name a directory."
            )
        return workspace

    @staticmethod
    def _validate_artifacts(
        rendered_artifacts: Sequence[Tuple[str, str, str]],
    ) -> None:
        """Structural validation of the rendered artifacts sequence."""
        if not isinstance(rendered_artifacts, (list, tuple)):
            raise ScaffoldingSpecificationError(
                "Assembly rendered artifacts must be a list or tuple."
            )
        if not rendered_artifacts:
            return
        for i, item in enumerate(rendered_artifacts):
            if not isinstance(item, (list, tuple)) or len(item) < 3:
                raise ScaffoldingSpecificationError(
                    f"Assembly rendered artifact at index {i} must be a "
                    "(path, content, code) tuple."
                )
            path, content, code = item[0], item[1], item[2]
            if not isinstance(path, str) or not isinstance(content, str):
                raise ScaffoldingSpecificationError(
                    f"Assembly rendered artifact at index {i}: path and "
                    "content must be strings."
                )
            if not isinstance(code, str):
                raise ScaffoldingSpecificationError(
                    f"Assembly rendered artifact at index {i}: code must "
                    "be a string."
                )

    @staticmethod
    def _preflight_unique_paths(
        artifacts: Sequence[_RenderedArtifact],
    ) -> None:
        """Reject duplicate logical destination paths before any write."""
        seen: set = set()
        for artifact in artifacts:
            logical = artifact.path.replace("\\", "/").rstrip("/")
            if logical in seen:
                raise DuplicateArtifactPathError(
                    f"Duplicate artifact destination path: '{logical}'."
                )
            seen.add(logical)


# =====================================================================
# Deterministic ordering
# =====================================================================

def _assembly_sort_key(artifact: _RenderedArtifact) -> Tuple[str, str]:
    """Stable ordering for rendered artifacts: normalized path, then content.

    This ensures deterministic assembly independent of input ordering.
    """
    normalized = artifact.path.replace("\\", "/").strip("/")
    return (normalized, artifact.content)
