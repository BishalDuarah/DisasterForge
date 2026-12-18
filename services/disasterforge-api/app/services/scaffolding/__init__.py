"""
Sprint 5.5A / 5.5B / 5.5C / 5.5D — Deterministic Scaffolding Engine.

Consumes only a validated, declarative ``GenerationSpecification`` and
materializes inert UTF-8 artifact text beneath an output workspace through the
``SafeFileWriter`` filesystem boundary. Sprint 5.5C adds directory tree
assembly via ``ApplicationDirectoryAssembler``; Sprint 5.5D adds optional
dependency manifest generation that flows through the same assembler boundary.

This package is framework- and disaster-domain-neutral. It performs NO
subprocess, shell, package-install, network, or LLM calls.
"""
from app.services.scaffolding.assembly import ApplicationDirectoryAssembler
from app.services.scaffolding.engine import (
    ArtifactRenderer,
    GeneratedFile,
    ScaffoldingEngine,
    ScaffoldingResult,
    StaticTextRenderer,
)
from app.services.scaffolding.filesystem import SafeFileWriter
from app.services.scaffolding.errors import (
    ArtifactWriteError,
    ConflictingDependencySpecificationError,
    DependencyEcosystemMismatchError,
    DependencyManifestError,
    DuplicateArtifactPathError,
    ExistingArtifactError,
    ManifestConfigurationError,
    RendererUnavailableError,
    ScaffoldingError,
    ScaffoldingPreflightError,
    ScaffoldingSpecificationError,
    TemplateConfigurationError,
    TemplateNotFoundError,
    TemplateRenderingError,
    TemplateVariableError,
    UnsafeArtifactPathError,
    UnsafeDependencyValueError,
    UnsafeTemplateError,
    UnsafeWorkspaceError,
    UnsupportedDependencyEcosystemError,
    UnsupportedDependencySpecificationError,
    UnsupportedTemplateSyntaxError,
)
from app.services.scaffolding.manifests import (
    DependencyManifestGenerator,
    ManifestArtifact,
    NpmPackageManifestGenerator,
    PythonRequirementsManifestGenerator,
    generate_manifests,
)
from app.services.scaffolding.renderers import (
    TemplateArtifactRenderer,
    TemplateConfiguration,
)

__all__ = [
    "ApplicationDirectoryAssembler",
    "ArtifactRenderer",
    "ArtifactWriteError",
    "ConflictingDependencySpecificationError",
    "DependencyEcosystemMismatchError",
    "DependencyManifestError",
    "DependencyManifestGenerator",
    "DuplicateArtifactPathError",
    "ExistingArtifactError",
    "GeneratedFile",
    "ManifestArtifact",
    "ManifestConfigurationError",
    "NpmPackageManifestGenerator",
    "PythonRequirementsManifestGenerator",
    "RendererUnavailableError",
    "SafeFileWriter",
    "ScaffoldingEngine",
    "ScaffoldingError",
    "ScaffoldingPreflightError",
    "ScaffoldingResult",
    "ScaffoldingSpecificationError",
    "StaticTextRenderer",
    "TemplateArtifactRenderer",
    "TemplateConfiguration",
    "TemplateConfigurationError",
    "TemplateNotFoundError",
    "TemplateRenderingError",
    "TemplateVariableError",
    "UnsafeArtifactPathError",
    "UnsafeDependencyValueError",
    "UnsafeTemplateError",
    "UnsafeWorkspaceError",
    "UnsupportedDependencyEcosystemError",
    "UnsupportedDependencySpecificationError",
    "UnsupportedTemplateSyntaxError",
    "generate_manifests",
]