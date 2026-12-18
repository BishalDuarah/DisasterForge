"""
Sprint 5.5D — Node.js package manifest generator.

Translates structured dependencies into a deterministic, declarative
``package.json`` manifest using canonical JSON serialization.

Defined contract for this phase (documented so behavior is reproducible):

  * Fixed key order: ``name``, ``private``, ``dependencies``.
  * ``name`` is the application code from the GenerationSpecification
    (already a valid, URL-safe slug).
  * ``private`` is always ``true``.
  * ``dependencies`` maps every declared dependency name to its exact declared
    version range, keyed in deterministic (sorted-by-name) order.
  * An unversioned dependency is REJECTED: the ``package.json`` manifest
    contract requires an explicit version range, and ``latest``/``*`` is never
    silently inferred.
  * Serialization: two-space indentation, UTF-8 output (``ensure_ascii=False``),
    trailing final newline. Identical input always yields identical bytes.
  * No resolution, no registry access, no lockfile, no execution.
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping, Optional, Sequence, Tuple

from app.schemas.generation_specification import GenerationSpecification
from app.services.scaffolding.errors import (
    UnsafeDependencyValueError,
    UnsupportedDependencySpecificationError,
)
from app.services.scaffolding.manifests.base import (
    ManifestArtifact,
    ResolvedDependency,
    _reject_control_characters,
    generate_manifest_for_ecosystem,
)


_ECOSYSTEM_NPM = "npm"

# Package names: optionally scoped ("@scope/name"), otherwise a URL-safe slug.
# Names may not begin with '.', '_', or '-'; '/' is reserved for the scope
# separator. This rejects path-traversal strings and shell metacharacters.
_NPM_NAME_RE = re.compile(
    r"^(?:@[A-Za-z0-9\-_]+/)?[A-Za-z0-9](?:[A-Za-z0-9._\-]*[A-Za-z0-9])?$"
)

# SemVer ranges may include operators, wildcards, hyphen ranges, and "||"
# unions — hence spaces and '|' are permitted. Shell substitution tokens,
# command separators, parentheses, and quotes are not.
_NPM_RANGE_RE = re.compile(r"^[A-Za-z0-9*~^<>=|xX .+\-_]+$")


def _validate_npm_name(value: str) -> str:
    _reject_control_characters(value)
    if not _NPM_NAME_RE.match(value):
        raise UnsafeDependencyValueError(
            "Dependency name is not a safe package-manifest name (leading "
            "'.', '_', or '-', path references, whitespace, and shell "
            "metacharacters are rejected)."
        )
    return value


def _validate_npm_range(value: str) -> str:
    _reject_control_characters(value)
    if value == "":
        return value
    if not _NPM_RANGE_RE.match(value):
        raise UnsafeDependencyValueError(
            "Dependency version range contains characters that are not safe "
            "for a package manifest (symbols such as '$', '`', ';', '&', "
            "quotes, and parentheses are rejected)."
        )
    return value


def _render_package_json(
    specification: GenerationSpecification,
    resolved: Sequence[ResolvedDependency],
) -> str:
    dependencies: dict = {}
    for dep in resolved:
        if not dep.specifier:
            raise UnsupportedDependencySpecificationError(
                f"Dependency '{dep.name}' has no version constraint; the "
                "package.json manifest contract requires an explicit version "
                "range and the generator never infers 'latest'."
            )
        dependencies[dep.name] = dep.specifier

    payload = {
        "name": specification.application.code,
        "private": True,
        "dependencies": dependencies,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


class NpmPackageManifestGenerator:
    """
    Deterministic ``package.json`` manifest generator for the ``npm``
    ecosystem.

    The generator is pure and effectively side-effect free: it performs no
    filesystem, network, registry, lockfile, install, or resolution activity
    and never mutates the specification or the profile configuration.
    """

    ecosystem: str = _ECOSYSTEM_NPM

    def generate(
        self,
        specification: GenerationSpecification,
        profile_config: Optional[Mapping[str, Any]] = None,
    ) -> Tuple[ManifestArtifact, ...]:
        return generate_manifest_for_ecosystem(
            specification,
            profile_config,
            ecosystem=self.ecosystem,
            validate_name=_validate_npm_name,
            validate_specifier=_validate_npm_range,
            renderer=_render_package_json,
        )