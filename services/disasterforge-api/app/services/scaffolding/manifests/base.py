"""
Sprint 5.5D — Dependency & Manifest Generation (core).

Pure, deterministic translation of the structured external-dependency data
already present in a :class:`GenerationSpecification` into declarative
manifest artifacts (e.g. ``requirements.txt``, ``package.json``).

Flow (inherits the existing assembly boundary):

    GenerationSpecification.external_dependencies
            +
    TechnologyProfile.configuration  (the 'manifest' contract)
            ↓
    DependencyManifestGenerator        (pure; no I/O, no execution)
            ↓
    ManifestArtifact(s)
            ↓
    ApplicationDirectoryAssembler → SafeFileWriter → workspace

Responsibilities (and only these):

  * translate structured dependency metadata into deterministic manifest text
  * preserve every declared dependency exactly as specified
  * fail explicitly on conflicts, mismatched ecosystems, and unsafe values

Explicitly NOT in scope:

  * package installation / resolution / downloading / lockfile resolution
  * package-manager, shell, subprocess, or arbitrary code execution
  * registry / network / host-environment inspection
  * inventing versions (``latest``/``*`` is never inferred)
  * any disaster- or FloodShield-specific logic

The generator treats dependency names and version specifiers as data, never as
executable instructions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from app.schemas.generation_specification import (
    ExternalPackageDependency,
    GenerationSpecification,
)
from app.services.scaffolding.errors import (
    ConflictingDependencySpecificationError,
    DependencyEcosystemMismatchError,
    ManifestConfigurationError,
    ScaffoldingSpecificationError,
    UnsafeDependencyValueError,
    UnsupportedDependencyEcosystemError,
)


# =====================================================================
# Manifest artifact result
# =====================================================================

@dataclass(frozen=True, slots=True)
class ManifestArtifact:
    """
    A deterministic, declarative manifest artifact destined for the workspace.

    ``path`` is a workspace-relative destination, ``content`` is inert UTF-8
    text, and ``code`` is a stable diagnostic code. Exactly the shape the
    ApplicationDirectoryAssembler consumes as ``(path, content, code)``.
    """
    path: str
    content: str
    code: str


# =====================================================================
# Manifest generator boundary
# =====================================================================

class DependencyManifestGenerator:
    """
    A pure, deterministic dependency → manifest producer.

    Implementations translate structured dependency metadata into one or more
    ``ManifestArtifact`` objects. They perform no filesystem, network,
    subprocess, or package-manager activity and never mutate their inputs.
    """

    ecosystem: str = ""

    def generate(
        self,
        specification: GenerationSpecification,
        profile_config: Optional[Mapping[str, Any]] = None,
    ) -> Tuple[ManifestArtifact, ...]:
        raise NotImplementedError


# =====================================================================
# Manifest configuration contract (TechnologyProfile.configuration)
# =====================================================================

_MANIFEST_SECTION_KEY = "manifest"
_MANIFEST_ECOSYSTEM_KEY = "ecosystem"
_MANIFEST_PATH_KEY = "path"


@dataclass(frozen=True, slots=True)
class ManifestConfig:
    """
    Parsed, validated ``manifest`` contract from a TechnologyProfile.

    The presence of the ``manifest`` section is an explicit, opt-in decision by
    the technology/template contract: a profile with no ``manifest`` section
    produces no manifests (regardless of declared dependencies). A
    ``manifest`` section selects exactly one ecosystem (which generator runs)
    and one workspace-relative output path.
    """
    ecosystem: str
    path: str


def parse_manifest_config(
    profile_config: Optional[Mapping[str, Any]],
) -> Optional[ManifestConfig]:
    """
    Read and validate the ``manifest`` contract from profile configuration.

    Returns ``None`` when no ``manifest`` section is declared (the profile does
    not opt into manifest generation). Raises ``ManifestConfigurationError``
    for any malformed or unsafe declaration.
    """
    if profile_config is None:
        return None
    if not isinstance(profile_config, dict):
        raise ManifestConfigurationError(
            "TechnologyProfile configuration must be a JSON object (dict)."
        )
    section = profile_config.get(_MANIFEST_SECTION_KEY)
    if section is None:
        return None
    if not isinstance(section, dict):
        raise ManifestConfigurationError(
            "The 'manifest' configuration section must be a JSON object."
        )

    ecosystem = section.get(_MANIFEST_ECOSYSTEM_KEY)
    if not isinstance(ecosystem, str) or not ecosystem.strip():
        raise ManifestConfigurationError(
            "The 'manifest' section must declare a non-empty 'ecosystem' string."
        )
    ecosystem = ecosystem.strip().lower()

    manifest_path = section.get(_MANIFEST_PATH_KEY)
    if not isinstance(manifest_path, str) or not manifest_path.strip():
        raise ManifestConfigurationError(
            "The 'manifest' section must declare a non-empty 'path' string."
        )
    _require_safe_manifest_path(manifest_path)

    return ManifestConfig(ecosystem=ecosystem, path=manifest_path.strip())


# =====================================================================
# Pure, filesystem-free path validation (mirrors the SafeFileWriter rules)
# =====================================================================

_WINDOWS_DRIVE_RE = re.compile(r"^[a-zA-Z]:")


def _has_unsafe_syntax(path: str) -> bool:
    """Structural path-safety check without touching the filesystem.

    Semantics match the SafeFileWriter boundary: no absolute/UNC/drive paths,
    no '.'/'..' segments, no NUL bytes, no doubled separators, no trailing-dot
    segments.
    """
    if not isinstance(path, str) or not path:
        return True
    if "\x00" in path:
        return True

    normalized = path.replace("\\", "/")

    if normalized.startswith("/"):
        return True
    if _WINDOWS_DRIVE_RE.match(normalized):
        return True

    segments = normalized.split("/")
    if any(seg in (".", "..") for seg in segments):
        return True
    if any(seg.endswith(".") for seg in segments if seg):
        return True
    if any(seg == "" and (i != 0 and i != len(segments) - 1)
           for i, seg in enumerate(segments)):
        return True

    return False


def _require_safe_manifest_path(path: str) -> None:
    if _has_unsafe_syntax(path):
        raise ManifestConfigurationError(
            "The 'manifest' path must be a safe workspace-relative path "
            "(no absolute/UNC/drive paths, no '.'/'..' segments, no null bytes)."
        )
    if not path.replace("\\", "/").strip("/"):
        raise ManifestConfigurationError(
            "The 'manifest' path must not be empty or whitespace-only."
        )


# =====================================================================
# Dependency extraction and safety
# =====================================================================

def _require_specification(specification: object) -> GenerationSpecification:
    if not isinstance(specification, GenerationSpecification):
        raise ScaffoldingSpecificationError(
            "Dependency manifest generation requires a validated "
            "GenerationSpecification."
        )
    return specification


def extract_dependencies(
    specification: GenerationSpecification,
) -> List[ExternalPackageDependency]:
    """
    Return the external dependencies as a fresh list.

    A structural check is performed so that non-dependency entries (which could
    only creep in through post-construction mutation) fail deterministically.
    """
    raw = specification.external_dependencies
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ScaffoldingSpecificationError(
            "GenerationSpecification.external_dependencies must be a list."
        )
    for item in raw:
        if not isinstance(item, ExternalPackageDependency):
            raise ScaffoldingSpecificationError(
                "Dependency manifest generation requires ExternalPackageDependency "
                "entries; found a non-dependency value."
            )
    return list(raw)


def _reject_control_characters(value: str) -> str:
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise UnsafeDependencyValueError(
            "Dependency names, version specifiers, and ecosystems must not "
            "contain control characters."
        )
    return value


def select_ecosystem_dependencies(
    dependencies: Sequence[ExternalPackageDependency],
    ecosystem: str,
) -> List[ExternalPackageDependency]:
    """
    Keep dependencies intended for ``ecosystem``.

    A dependency without an explicit ecosystem is assumed to belong to the
    configured manifest ecosystem. A dependency that explicitly declares a
    DIFFERENT ecosystem is never silently skipped or mis-placed: it fails
    deterministically.
    """
    selected: List[ExternalPackageDependency] = []
    for dep in dependencies:
        declared = (dep.ecosystem or "").strip().lower()
        if declared and declared != ecosystem:
            raise DependencyEcosystemMismatchError(
                f"Dependency '{dep.name}' declares ecosystem '{declared}', "
                f"which conflicts with the manifest ecosystem '{ecosystem}'."
            )
        selected.append(dep)
    return selected


@dataclass(frozen=True, slots=True)
class ResolvedDependency:
    """
    A de-duplicated, deterministically ordered dependency for one ecosystem.

    ``specifier`` is the exact declared version constraint (the empty string
    means the dependency is unversioned). Nothing is invented: no ``latest``
    and no ``*`` is inferred.
    """
    name: str
    specifier: str
    ecosystem: str


def resolve_manifest_dependencies(
    dependencies: Sequence[ExternalPackageDependency],
    ecosystem: str,
    validate_name: Callable[[str], str],
    validate_specifier: Callable[[str], str],
) -> Tuple[ResolvedDependency, ...]:
    """
    De-duplicate, order, and validate dependencies for manifest emission.

    Deterministic duplicate behavior:

      * identical duplicates (same name AND same normalized specifier) are
        merged into a single manifest entry
      * the same name with DIFFERENT specifiers is a hard conflict and raises
        ``ConflictingDependencySpecificationError`` — one side is never
        silently preferred

    The result is sorted by ``(name, specifier)`` so output is independent of
    input ordering.
    """
    grouped: Dict[str, str] = {}
    for dep in dependencies:
        name = _reject_control_characters(dep.name).strip()
        specifier = (dep.version_constraint or "").strip()
        validate_name(name)
        validate_specifier(specifier)

        if name in grouped:
            if grouped[name] != specifier:
                raise ConflictingDependencySpecificationError(
                    f"Dependency '{name}' is declared with conflicting "
                    "version constraints in the generation specification."
                )
            continue
        grouped[name] = specifier

    resolved = sorted(
        (
            ResolvedDependency(name=name, specifier=specifier, ecosystem=ecosystem)
            for name, specifier in grouped.items()
        ),
        key=lambda r: (r.name, r.specifier),
    )
    return tuple(resolved)


def generate_manifest_for_ecosystem(
    specification: GenerationSpecification,
    profile_config: Optional[Mapping[str, Any]],
    ecosystem: str,
    validate_name: Callable[[str], str],
    validate_specifier: Callable[[str], str],
    renderer: Callable[[GenerationSpecification, Sequence[ResolvedDependency]], str],
) -> Tuple[ManifestArtifact, ...]:
    """
    Shared deterministic driver for every concrete manifest generator.

    No files are written, nothing is executed, and neither the specification
    nor the profile configuration is mutated.
    """
    spec = _require_specification(specification)
    config = parse_manifest_config(profile_config)
    if config is None:
        return ()
    if config.ecosystem != ecosystem:
        raise UnsupportedDependencyEcosystemError(
            f"This manifest generator supports ecosystem '{ecosystem}', but "
            f"the technology profile requested '{config.ecosystem}'."
        )

    dependencies = select_ecosystem_dependencies(
        extract_dependencies(spec), config.ecosystem
    )
    resolved = resolve_manifest_dependencies(
        dependencies, config.ecosystem, validate_name, validate_specifier
    )
    content = renderer(spec, resolved)
    code = f"manifest-{config.ecosystem}-{config.path.replace('/', '_')}"
    return (ManifestArtifact(path=config.path, content=content, code=code),)