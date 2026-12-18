"""
Sprint 6.5 — Artifact Content Inspection (read-only).

Two layered pieces:

  * ``ArtifactContentReader`` — the ONLY object that opens a generated file
    for inspection. It resolves a *trusted, persisted* logical artifact path
    against a server-controlled generation workspace and serves a bounded
    UTF-8 text payload. It never follows symlinks/junctions, never reads
    beyond ``ARTIFACT_CONTENT_MAX_BYTES``, and never exposes physical paths.

  * ``ApplicationArtifactContentService`` — the endpoint-facing boundary. It
    keeps every lookup project/application/generation-scoped at the query
    level and returns the public ``ApplicationArtifactContentResponse`` DTO.

SECURITY CONTRACT
-----------------
The reader treats persisted artifact metadata as *trusted* (produced by the
server's own scaffolder), yet it still defends the filesystem boundary as if
the path were hostile:

  - rejects absolute / drive / UNC / ``.`` / ``..`` / empty / null-byte paths
    (reusing the Sprint 5.5A syntax validator verbatim),
  - rejects every symlink and junction (``mklink /J``) component beneath the
    generation workspace, so inspection never traverses links,
  - re-checks containment on the fully-resolved path (separator aware),
  - rejects directories -> treated as unreadable text,
  - reads a strict maximum of ``ARTIFACT_CONTENT_MAX_BYTES`` bytes (the size
    check and the bounded read are both enforced, defeating time-of-check /
    time-of-use growth),
  - decodes strictly as UTF-8: anything else is rejected as non-text,
  - error messages never include exception text, absolute paths, or the
    physical workspace location.

This module performs NO HTTP, NO DB writes, NO LLM/network calls, and NO
mutating filesystem operations.
"""
from __future__ import annotations

import hashlib
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.repositories.application import ApplicationRepository
from app.repositories.application_generation import ApplicationGenerationRepository
from app.schemas.application_generation import (
    ApplicationArtifactContentResponse,
)
from app.services.scaffolding.filesystem import (
    _has_unsafe_syntax,
    _normalized_relative,
    _strictly_within,
)


# =====================================================================
# Errors (path-free, scrub-safe by construction)
# =====================================================================

class ArtifactContentError(ValueError):
    """Base error for the artifact-inspection reader/service."""


class ArtifactContentPathError(ArtifactContentError):
    """Raised when the persisted artifact path is unsafe or unresolvable."""


class ArtifactContentNotFoundError(ArtifactContentError):
    """Raised when the artifact payload cannot be found on disk."""


class ArtifactContentUnsupportedError(ArtifactContentError):
    """Raised when the payload is not readable UTF-8 text (binary / directory)."""


class ArtifactContentTooLargeError(ArtifactContentError):
    """Raised when the payload exceeds the configured inspection limit."""


# =====================================================================
# Result type
# =====================================================================

@dataclass(frozen=True)
class ArtifactContent:
    """Bounded, browser-safe text payload of one generated artifact.

    ``path`` is the logical, workspace-relative artifact path (the persisted
    value) — never a physical server location. ``size`` and ``sha256`` are
    computed over the exact UTF-8 bytes served.
    """

    path: str
    size: int
    sha256: str
    content: str


# =====================================================================
# ArtifactContentReader (pure filesystem safety boundary)
# =====================================================================

class ArtifactContentReader:
    """Safely resolves and reads one persisted artifact payload.

    The generation workspace is always derived from server-controlled
    identities: ``{WORKSPACE_ROOT}/project-{project_id}/generation-{generation_id}``
    (the Sprint 6.0 review §11.3 convention now guaranteed by the coordinator,
    which persists exactly the generation id used for the directory suffix).
    """

    def __init__(self, workspace_root: Optional[str] = None) -> None:
        self._root = workspace_root

    def resolve_root(self) -> Path:
        return Path(self._root or settings.WORKSPACE_ROOT)

    def resolve_generation_workspace(
        self,
        *,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
    ) -> Path:
        """Absolute, realpath-resolved generation workspace path."""
        return (
            self.resolve_root().resolve() / f"project-{project_id}" / f"generation-{generation_id}"
        )

    def resolve_contained_path(
        self,
        *,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
        artifact_path: str,
    ) -> Path:
        """Resolve the logical path inside the generation workspace, or raise.

        Performs structural validation, symlink/junction rejection, and a
        final resolved-path containment check. Returns the (still possibly
        missing) candidate path; the caller decides existence/type handling.
        """
        if _has_unsafe_syntax(artifact_path):
            raise ArtifactContentPathError(
                "Artifact path is not a safe workspace-relative path."
            )
        rel = _normalized_relative(artifact_path)
        if not rel or not rel.strip():
            raise ArtifactContentPathError(
                "Artifact path must not be empty or whitespace-only."
            )

        workspace = self.resolve_generation_workspace(
            project_id=project_id,
            generation_id=generation_id,
        )
        candidate = Path(os.path.join(str(workspace), *rel.split("/")))

        # Symlink/junction safety: no component beneath the generation
        # workspace may be a symlink/junction, even when the link stays inside
        # the workspace — inspection never traverses links. On Windows,
        # directory junctions (``mklink /J``) are reparse points that
        # ``is_symlink()`` reports as False, so both predicates are checked
        # explicitly (``is_junction`` exists on Python 3.12+).
        has_junction = getattr(Path, "is_junction", None)
        current: Optional[Path] = candidate
        while current is not None:
            if current.is_symlink() or (has_junction and has_junction(current)):
                raise ArtifactContentPathError(
                    "Artifact path resolves through a symbolic link or junction."
                )
            if current == workspace:
                break
            current = current.parent

        resolved = Path(os.path.realpath(str(candidate)))
        if resolved.exists() and not _strictly_within(resolved, workspace):
            raise ArtifactContentPathError(
                "Artifact path resolves outside the generation workspace."
            )
        return candidate

    def read(
        self,
        *,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
        artifact_path: str,
        max_bytes: Optional[int] = None,
    ) -> ArtifactContent:
        """Read a bounded UTF-8 text payload for one persisted artifact.

        Raises:
            ArtifactContentPathError: unsafe/uncontrollable path.
            ArtifactContentNotFoundError: missing file (or unreadable).
            ArtifactContentTooLargeError: payload exceeds the limit.
            ArtifactContentUnsupportedError: directory / not UTF-8 text.
        """
        limit = (
            int(max_bytes)
            if max_bytes is not None
            else int(settings.ARTIFACT_CONTENT_MAX_BYTES)
        )
        if limit <= 0:
            raise ArtifactContentTooLargeError(
                "Artifact inspection limit must be positive."
            )

        rel = _normalized_relative(artifact_path)
        candidate = self.resolve_contained_path(
            project_id=project_id,
            generation_id=generation_id,
            artifact_path=artifact_path,
        )

        if candidate.is_dir():
            raise ArtifactContentUnsupportedError(
                "Artifact path is not a regular text file."
            )

        try:
            stat = candidate.stat()
        except FileNotFoundError:
            raise ArtifactContentNotFoundError("Artifact content not found.")
        except OSError:
            raise ArtifactContentNotFoundError("Artifact content not found.")

        if stat.st_size > limit:
            raise ArtifactContentTooLargeError(
                "Artifact payload exceeds the inspection size limit."
            )

        try:
            with candidate.open("rb") as handle:
                data = handle.read(limit + 1)
        except FileNotFoundError:
            raise ArtifactContentNotFoundError("Artifact content not found.")
        except OSError:
            raise ArtifactContentNotFoundError("Artifact content not found.")

        # Time-of-check / time-of-use growth guard: re-assert the bound on the
        # exact bytes that will be served.
        if len(data) > limit:
            raise ArtifactContentTooLargeError(
                "Artifact payload exceeds the inspection size limit."
            )

        try:
            content = data.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            raise ArtifactContentUnsupportedError(
                "Artifact payload is not readable as UTF-8 text."
            )

        return ArtifactContent(
            path=rel,
            size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            content=content,
        )


artifact_content_reader = ArtifactContentReader()


# =====================================================================
# ApplicationArtifactContentService (project-scoped endpoint boundary)
# =====================================================================

class ApplicationArtifactContentService:
    """Project-scoped, read-only boundary serving artifact text payloads.

    Every lookup is scoped at the query level (project -> application ->
    generation -> artifact) so cross-project accesses are indistinguishable
    from misses and are never answered.
    """

    def __init__(
        self,
        *,
        app_repo: Optional[ApplicationRepository] = None,
        gen_repo: Optional[ApplicationGenerationRepository] = None,
        reader: Optional[ArtifactContentReader] = None,
    ) -> None:
        self._app_repo = app_repo or ApplicationRepository()
        self._gen_repo = gen_repo or ApplicationGenerationRepository()
        self._reader = reader or artifact_content_reader

    async def get_artifact_content(
        self,
        db: AsyncSession,
        *,
        project_id: uuid.UUID,
        application_id: uuid.UUID,
        generation_id: uuid.UUID,
        artifact_id: uuid.UUID,
    ) -> ApplicationArtifactContentResponse:
        """Return the bounded text payload of one persisted artifact.

        Verification order (all project-scoped):
          1. the application belongs to the project,
          2. the generation belongs to that application,
          3. the artifact belongs to that application AND generation.

        Any miss raises ``ArtifactContentNotFoundError`` (no existence leak).
        Filesystem failures are surfaced through the reader's path-free errors.
        """
        application = await self._app_repo.get_by_id(db, project_id, application_id)
        if application is None:
            raise ArtifactContentNotFoundError("Artifact content not found.")

        generation = await self._gen_repo.get_by_id_for_application(
            db, project_id, application.source_plan_id, generation_id
        )
        if generation is None:
            raise ArtifactContentNotFoundError("Artifact content not found.")

        artifact = await self._app_repo.get_artifact_by_id_for_generation(
            db,
            project_id=project_id,
            application_id=application_id,
            generation_id=generation_id,
            artifact_id=artifact_id,
        )
        if artifact is None:
            raise ArtifactContentNotFoundError("Artifact content not found.")

        payload = self._reader.read(
            project_id=project_id,
            generation_id=generation.id,
            artifact_path=artifact.artifact_path,
        )

        return ApplicationArtifactContentResponse(
            id=artifact.id,
            application_id=application_id,
            generation_id=generation.id,
            module_id=artifact.module_id,
            artifact_path=payload.path,
            artifact_type=artifact.artifact_type,
            size=payload.size,
            sha256=payload.sha256,
            content=payload.content,
        )


application_artifact_content_service = ApplicationArtifactContentService()


async def get_artifact_content(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    application_id: uuid.UUID,
    generation_id: uuid.UUID,
    artifact_id: uuid.UUID,
) -> ApplicationArtifactContentResponse:
    """Module-level convenience wrapper over the singleton service."""
    return await application_artifact_content_service.get_artifact_content(
        db,
        project_id=project_id,
        application_id=application_id,
        generation_id=generation_id,
        artifact_id=artifact_id,
    )