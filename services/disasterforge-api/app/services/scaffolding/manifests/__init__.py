"""
Sprint 5.5D — Dependency & Manifest Generation.

Provides deterministic, ecosystem-scoped manifest generators that translate the
structured dependency data already present in a ``GenerationSpecification``
into declarative manifest artifacts (``requirements.txt``, ``package.json``).

TechnologyProfile integration: the ``manifest`` section of ``configuration``
selects the ecosystem (and therefore the manifest format) plus the output path:

.. code-block:: json

    {
      "manifest": { "ecosystem": "pypi", "path": "requirements.txt" }
    }

Dispatch is generic: ``generate_manifests`` resolves the configured ecosystem
to its generator through a registry, so adding a new format later never
requires changing the scaffolding engine. Requesting an ecosystem with no
generator fails explicitly.

All generators are pure, deterministic, framework-neutral, disaster-neutral,
filesystem-independent, and network-independent, and share the same safety and
duplicate-detection rules defined in ``base``.
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Tuple

from app.schemas.generation_specification import GenerationSpecification
from app.services.scaffolding.errors import UnsupportedDependencyEcosystemError
from app.services.scaffolding.manifests.base import (
    DependencyManifestGenerator,
    ManifestArtifact,
    parse_manifest_config,
)
from app.services.scaffolding.manifests.node import NpmPackageManifestGenerator
from app.services.scaffolding.manifests.python import (
    PythonRequirementsManifestGenerator,
)

# Ecosystem → generator factory. Adding a future format only requires
# registering a new entry here; the engine and dispatch logic stay generic.
_ECOSYSTEM_TO_GENERATOR: Dict[str, type] = {
    "pypi": PythonRequirementsManifestGenerator,
    "npm": NpmPackageManifestGenerator,
}

_SUPPORTED_ECOSYSTEMS = tuple(sorted(_ECOSYSTEM_TO_GENERATOR))


def generate_manifests(
    specification: GenerationSpecification,
    profile_config: Optional[Mapping[str, Any]] = None,
) -> Tuple[ManifestArtifact, ...]:
    """
    Deterministically generate manifest artifacts for ``specification``.

    Args:
        specification: The validated GenerationSpecification (never mutated).
        profile_config: The TechnologyProfile ``configuration`` JSON object.
            Its ``manifest`` section is the explicit opt-in contract that
            selects one ecosystem and one output path.

    Returns:
        A deterministic tuple of ``ManifestArtifact`` objects. An empty tuple
        is returned when the profile does not declare a ``manifest`` section.

    Raises:
        UnsupportedDependencyEcosystemError: the configured ecosystem has no
            manifest generator.
        DependencyManifestError subclasses: malformed manifest configuration,
            conflicting dependencies, mismatched ecosystems, unsafe values.
    """
    config = parse_manifest_config(profile_config)
    if config is None:
        return ()

    generator_type = _ECOSYSTEM_TO_GENERATOR.get(config.ecosystem)
    if generator_type is None:
        raise UnsupportedDependencyEcosystemError(
            f"Unsupported dependency ecosystem '{config.ecosystem}'. "
            f"Supported ecosystems: {', '.join(_SUPPORTED_ECOSYSTEMS)}."
        )
    return generator_type().generate(specification, profile_config)


__all__ = [
    "DependencyManifestGenerator",
    "ManifestArtifact",
    "NpmPackageManifestGenerator",
    "PythonRequirementsManifestGenerator",
    "generate_manifests",
    "parse_manifest_config",
]