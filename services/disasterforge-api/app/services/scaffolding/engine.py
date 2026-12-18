"""
Sprint 5.5A / 5.5C / 5.5D — Deterministic Scaffolding Engine core.

The engine consumes only a validated, declarative ``GenerationSpecification``
plus an output workspace root and produces a deterministic ``ScaffoldingResult``.

Architecture (Sprint 5.5C + 5.5D):

    GenerationSpecification
            ↓
    ScaffoldingEngine
            ↓
    Preflight            (path/duplicate/dependency/renderer checks)
            ↓
    Renderer abstraction (ArtifactRenderer → inert UTF-8 text)
            +
    DependencyManifestGenerator  (→ deterministic manifest artifacts)
            ↓
    ApplicationDirectoryAssembler  (directory tree assembly)
            ↓
    SafeFileWriter
            ↓
    Generated Files

The engine is intentionally generic. It does NOT know about FastAPI, React,
Vite, PostgreSQL, Gemini, or any particular disaster domain. Artifact content
is inert text: nothing is executed, installed, or invoked. Dependency manifest
generation is an optional, injectable stage that consumes the same validated
specification and never bypasses the assembler or the file-writer boundary.

Atomicity contract:
  * Preflight runs against the whole specification first. If preflight fails,
    ZERO files are written.
  * Artifacts are processed in a deterministic order (by ``path``, then
    ``code``). The original specification is never mutated.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Protocol, Sequence, Tuple

from app.schemas.generation_specification import (
    ArtifactSpecification,
    GenerationSpecification,
)
from app.services.scaffolding.errors import (
    DuplicateArtifactPathError,
    RendererUnavailableError,
    ScaffoldingError,
    ScaffoldingPreflightError,
    ScaffoldingSpecificationError,
    UnsafeArtifactPathError,
    UnsafeWorkspaceError,
)
from app.services.scaffolding.assembly import ApplicationDirectoryAssembler
from app.services.scaffolding.filesystem import GeneratedFile, SafeFileWriter
from app.services.scaffolding.manifests import (
    DependencyManifestGenerator,
    ManifestArtifact,
)


# =====================================================================
# Result types
# =====================================================================

@dataclass(frozen=True)
class ScaffoldingResult:
    """
    Deterministic outcome of a scaffolding run.

    Only deterministic information is included: no timestamps, no database
    IDs, no environment variables, no secrets, and no machine-specific
    absolute paths. ``workspace`` is a normalized workspace-relative marker
    (always ``"."`` success marker) rather than the arbitrary host path.
    """
    files: Tuple[GeneratedFile, ...] = ()
    workspace: str = "."

    def as_dict(self) -> dict:
        return {
            "files": [f.as_dict() for f in self.files],
            "workspace": self.workspace,
        }


# =====================================================================
# Renderer abstraction (framework-free)
# =====================================================================

class ArtifactRenderer(Protocol):
    """
    A narrow content-production boundary.

    Implementations map an ``ArtifactSpecification`` to inert UTF-8 text.
    No framework-specific renderers exist in this phase. Content returned by
    a renderer is NEVER executed or interpreted by the engine.
    """

    def render(self, artifact: ArtifactSpecification) -> str:
        """Return the inert textual content for ``artifact``."""
        ...


class StaticTextRenderer:
    """
    Deterministic test/double renderer: returns the artifact code verbatim.

    Content is inert text: the engine writes it as data and never executes it.
    """

    def render(self, artifact: ArtifactSpecification) -> str:
        return artifact.code


# =====================================================================
# Deterministic ordering
# =====================================================================

def _artifact_sort_key(artifact: ArtifactSpecification) -> Tuple[str, str]:
    """Stable ordering for artifacts: by normalized path, then by code.

    This avoids depending on database ordering, filesystem ordering, object
    identity, or hash/random ordering.
    """
    path_part = "/".join(
        p for p in artifact.path.replace("\\", "/").split("/") if p
    )
    return (path_part, artifact.code)


# =====================================================================
# ScaffoldingEngine
# =====================================================================

class ScaffoldingEngine:
    """
    Deterministically materializes a validated ``GenerationSpecification``
    into a workspace beneath an output root.

    The engine performs a full preflight stage before touching the filesystem.
    If preflight fails, zero files are written.
    """

    def __init__(
        self,
        renderer: Optional[ArtifactRenderer] = None,
        file_writer: Optional[SafeFileWriter] = None,
        assembler: Optional[ApplicationDirectoryAssembler] = None,
        manifest_generator: Optional[DependencyManifestGenerator] = None,
        manifest_profile_config: Optional[dict] = None,
    ) -> None:
        self._renderer: Optional[ArtifactRenderer] = renderer
        self._file_writer: Optional[SafeFileWriter] = file_writer
        self._assembler: Optional[ApplicationDirectoryAssembler] = assembler
        self._manifest_generator: Optional[DependencyManifestGenerator] = manifest_generator
        self._manifest_profile_config: Optional[dict] = (
            dict(manifest_profile_config)
            if manifest_profile_config is not None
            else None
        )

    @property
    def renderer(self) -> Optional[ArtifactRenderer]:
        return self._renderer

    @renderer.setter
    def renderer(self, value: Optional[ArtifactRenderer]) -> None:
        self._renderer = value

    @property
    def assembler(self) -> Optional[ApplicationDirectoryAssembler]:
        return self._assembler

    @assembler.setter
    def assembler(self, value: Optional[ApplicationDirectoryAssembler]) -> None:
        self._assembler = value

    @property
    def manifest_generator(self) -> Optional[DependencyManifestGenerator]:
        return self._manifest_generator

    @manifest_generator.setter
    def manifest_generator(
        self, value: Optional[DependencyManifestGenerator]
    ) -> None:
        self._manifest_generator = value

    @property
    def manifest_profile_config(self) -> Optional[dict]:
        return self._manifest_profile_config

    @manifest_profile_config.setter
    def manifest_profile_config(self, value: Optional[dict]) -> None:
        self._manifest_profile_config = (
            dict(value) if value is not None else None
        )

    # =================================================================
    # Public contract
    # =================================================================

    def scaffold(
        self,
        specification: GenerationSpecification,
        workspace_root: Path | str,
    ) -> ScaffoldingResult:
        """Materialize ``specification`` beneath ``workspace_root``.

        Steps (Sprint 5.5C + 5.5D):
          1. Validate the specification and workspace structurally.
          2. Run preflight (duplicate paths, renderer availability).
          3. For each artifact in deterministic order, render inert text.
          4. If a ``DependencyManifestGenerator`` is configured, generate
             deterministic manifest artifacts from the specification's external
             dependencies and the technology profile configuration.
          5. Delegate directory tree assembly to the
             ``ApplicationDirectoryAssembler``, which writes the combined set
             through the ``SafeFileWriter`` security boundary. Manifest/template
             path collisions are detected by the assembler before any write.

        Raises ``ScaffoldingPreflightError`` (or a more specific
        ``ScaffoldingError`` subclass) if anything fails before or during the
        write. On preflight failure ZERO files are written.

        The original ``specification`` is never mutated.
        """
        self._validate_specification_structure(specification)
        workspace_root_path = self._validate_workspace(workspace_root)
        writer = self._file_writer or SafeFileWriter(workspace_root_path)

        ordered = sorted(specification.artifacts, key=_artifact_sort_key)
        self._preflight_unique_paths(ordered)
        prepared = self._prepare_render_plan(ordered)
        self._ensure_empty_workspace_validity(writer)

        rendered = [(artifact.path, content, artifact.code)
                    for artifact, content in prepared]
        rendered.extend(self._generate_manifests(specification))

        assembler = self._assembler or ApplicationDirectoryAssembler(writer)
        generated = assembler.assemble(workspace_root_path, rendered)

        return ScaffoldingResult(
            files=generated,
            workspace=".",
        )

    def _generate_manifests(
        self,
        specification: GenerationSpecification,
    ) -> List:
        """Generate deterministic manifest artifacts, if a generator is set.

        Runs before any write. Errors propagate as controlled ``ScaffoldingError``
        subclasses so preflight fails with ZERO files written.
        """
        if self._manifest_generator is None:
            return []
        try:
            manifests = self._manifest_generator.generate(
                specification, self._manifest_profile_config
            )
        except ScaffoldingError:
            raise
        except Exception as exc:
            raise ScaffoldingPreflightError(
                "Dependency manifest generation failed during preflight "
                f"({exc.__class__.__name__})."
            ) from exc

        rendered: List = []
        for manifest in manifests:
            if not isinstance(manifest, ManifestArtifact):
                raise ScaffoldingPreflightError(
                    "Dependency manifest generation returned a non-manifest "
                    "artifact."
                )
            if not isinstance(manifest.path, str) or not isinstance(
                manifest.content, str
            ):
                raise ScaffoldingPreflightError(
                    "Dependency manifest artifact path and content must be "
                    "UTF-8 text."
                )
            rendered.append((manifest.path, manifest.content, manifest.code))
        return rendered

    # =================================================================
    # Structure validation (defensive, no naming reconstruction)
    # =================================================================

    def _validate_specification_structure(
        self,
        specification: object,
    ) -> None:
        if not isinstance(specification, GenerationSpecification):
            raise ScaffoldingSpecificationError(
                "Scaffolding requires a validated GenerationSpecification."
            )
        if specification.application is None:
            raise ScaffoldingSpecificationError(
                "Scaffolding requires application metadata."
            )
        if specification.artifacts is None:
            raise ScaffoldingSpecificationError(
                "Scaffolding requires an artifacts collection."
            )

    @staticmethod
    def _validate_workspace(workspace_root: Path | str) -> Path:
        if not isinstance(workspace_root, (Path, str)) or not workspace_root:
            raise UnsafeWorkspaceError(
                "Scaffolding requires a non-empty output workspace root."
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
    def _preflight_unique_paths(
        artifacts: Sequence[ArtifactSpecification],
    ) -> None:
        """Preflight: reject duplicate logical destination paths.

        Duplicate detection happens before any write; no files are created on
        failure.
        """
        seen: set = set()
        for artifact in artifacts:
            logical = artifact.path.replace("\\", "/").rstrip("/")
            if logical in seen:
                raise DuplicateArtifactPathError(
                    f"Duplicate artifact destination path: '{logical}'."
                )
            seen.add(logical)

    def _prepare_render_plan(
        self,
        artifacts: Sequence[ArtifactSpecification],
    ) -> List:
        """Preflight: render every artifact exactly once into inert text.

        If rendering fails, a controlled ``ScaffoldingPreflightError`` is
        raised and ZERO files are written. The prepared content is cached so
        the write phase never re-invokes the renderer.
        """
        if self._renderer is None:
            raise RendererUnavailableError(
                "No ArtifactRenderer is configured for the scaffolding engine."
            )
        plan: List = []
        for artifact in artifacts:
            try:
                content = self._renderer.render(artifact)
            except ScaffoldingError:
                raise
            except Exception as exc:
                raise ScaffoldingPreflightError(
                    "Artifact content rendering failed during preflight for "
                    f"artifact '{artifact.code}' "
                    f"({exc.__class__.__name__})."
                ) from exc
            if not isinstance(content, str):
                raise ScaffoldingPreflightError(
                    "Artifact content must be UTF-8 text; "
                    f"renderer returned '{type(content).__name__}' for "
                    f"artifact '{artifact.code}'."
                )
            plan.append((artifact, content))
        return plan

    @staticmethod
    def _ensure_empty_workspace_validity(writer: SafeFileWriter) -> None:
        """Preflight: the writer must judge its workspace root usable."""
        try:
            probe = writer.workspace_root
            Path(probe)
        except Exception as exc:  # pragma: no cover - defensive
            raise UnsafeWorkspaceError(
                "The scaffolding workspace root is not usable "
                f"({exc.__class__.__name__})."
            ) from exc