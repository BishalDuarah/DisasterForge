"""
Sprint 5.5A / 5.5B / 5.5D — Deterministic Scaffolding Engine domain errors.

A small, focused error hierarchy for the scaffolding engine, its safe
filesystem abstraction, template-driven artifact rendering, and dependency
manifest generation. Messages are deliberately generic: they never expose
secrets, machine-specific absolute paths, or internal stack traces.
"""
from typing import Optional


class ScaffoldingError(Exception):
    """Base class for all deterministic scaffolding engine errors."""


class UnsafeWorkspaceError(ScaffoldingError):
    """The configured scaffolding workspace root is unsafe or unusable."""


class UnsafeArtifactPathError(ScaffoldingError):
    """An artifact path violates the engine's path-safety contract."""


class DuplicateArtifactPathError(ScaffoldingError):
    """Two artifacts resolve to the same destination path."""


class ArtifactWriteError(ScaffoldingError):
    """A file write within the workspace failed."""


class ExistingArtifactError(ScaffoldingError):
    """
    An artifact destination already exists and overwriting is not allowed.

    Overwrite policy: an existing destination is never silently replaced.
    """


class ScaffoldingPreflightError(ScaffoldingError):
    """The preflight stage rejected the specification (zero files written)."""


class RendererUnavailableError(ScaffoldingError):
    """No renderer is available to produce content for an artifact."""


class ScaffoldingSpecificationError(ScaffoldingError):
    """The supplied specification is not structurally consumable by the engine."""


# =====================================================================
# Sprint 5.5B — Template-driven renderer errors
# =====================================================================


class TemplateRenderingError(ScaffoldingError):
    """Template-driven artifact rendering failed."""


class TemplateNotFoundError(TemplateRenderingError):
    """No template definition exists for the requested artifact."""


class TemplateVariableError(TemplateRenderingError):
    """A template references an unknown or invalid variable."""


class UnsafeTemplateError(TemplateRenderingError):
    """A template contains disallowed constructs (code execution, imports, etc.)."""


class UnsupportedTemplateSyntaxError(TemplateRenderingError):
    """A template uses a placeholder syntax that is not supported."""


class TemplateConfigurationError(TemplateRenderingError):
    """The template configuration structure is invalid or incomplete."""


# =====================================================================
# Sprint 5.5D — Dependency & manifest generation errors
# =====================================================================


class DependencyManifestError(ScaffoldingError):
    """Base class for dependency-manifest generation failures."""


class ManifestConfigurationError(DependencyManifestError):
    """The technology-profile manifest contract is missing or invalid."""


class UnsupportedDependencyEcosystemError(DependencyManifestError):
    """No manifest generator exists for the requested ecosystem."""


class DependencyEcosystemMismatchError(DependencyManifestError):
    """A dependency's ecosystem conflicts with the configured manifest ecosystem."""


class ConflictingDependencySpecificationError(DependencyManifestError):
    """The same dependency is declared with conflicting constraints."""


class UnsupportedDependencySpecificationError(DependencyManifestError):
    """A dependency cannot be represented by the requested manifest format."""


class UnsafeDependencyValueError(DependencyManifestError):
    """A dependency name/constraint contains unsafe characters."""


def _generic_message(detail: str) -> str:
    """Wrap a generic, path-free detail into a single-line safe message."""
    detail = " ".join(str(detail).split())
    if not detail:
        return "Scaffolding failed."
    return detail[:500]