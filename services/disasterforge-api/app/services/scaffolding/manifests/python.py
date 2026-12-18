"""
Sprint 5.5D — Python requirements manifest generator.

Translates structured dependencies into a deterministic, declarative
``requirements.txt``-style manifest.

Defined contract for this phase (documented so behavior is reproducible):

  * One dependency per line, ordered by dependency name (then specifier).
  * Each line is ``name`` followed by the exact declared version constraint
    with no separator (``fastapi==0.116.1``, ``pydantic>=2.0``, ``httpx``).
  * Version specifiers may be a plain version or a comma-separated set of
    operator-prefixed versions. PEP 508 markers, environment markers, extras,
    and URL/editable references are outside this contract and rejected.
  * Newline policy: each entry is terminated by exactly one ``\\n`` (the final
    line is newline-terminated). Encoding is UTF-8 without BOM, applied by the
    SafeFileWriter boundary.
  * Identical duplicates collapse; conflicting constraints raise a
    deterministic conflict error.
  * Nothing is resolved, installed, or executed. ``latest``/``*`` is never
    inferred.
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Optional, Sequence, Tuple

from app.schemas.generation_specification import GenerationSpecification
from app.services.scaffolding.errors import UnsafeDependencyValueError
from app.services.scaffolding.manifests.base import (
    ManifestArtifact,
    ResolvedDependency,
    _reject_control_characters,
    generate_manifest_for_ecosystem,
)


# "pypi" is the conventional ecosystem value used by the existing
# GenerationSpecification contract for Python packages.
_ECOSYSTEM_PYPI = "pypi"

# Package names: ASCII letters/digits plus '.', '_', '-'. No leading/trailing
# punctuation, no markers/extras syntax, no whitespace or shell metacharacters.
_PYPI_NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._\-]*[A-Za-z0-9])?$")

# Version specifier: optional operator-prefixed token(s), comma-separated.
# Operators: ===, ==, !=, >=, <=, ~=, <, >. Tokens: digits/letters plus
# '.', '*', '+', '!', '_', '-'. This excludes whitespace, markers (';'),
# shell metacharacters, parentheses, and quotes.
_PYPI_SPECIFIER_RE = re.compile(
    r"^(?:(?:===|==|!=|>=|<=|~=|>|<)?[A-Za-z0-9.*+!_\-]+)"
    r"(?:,(?:===|==|!=|>=|<=|~=|>|<)?[A-Za-z0-9.*+!_\-]+)*$"
)


def _validate_pypi_name(value: str) -> str:
    _reject_control_characters(value)
    if not _PYPI_NAME_RE.match(value):
        raise UnsafeDependencyValueError(
            "Dependency name contains characters that are not safe for a "
            "requirements manifest (only letters, digits, '.', '_', '-' are "
            "permitted; shell metacharacters, markers, extras, and path "
            "references are rejected)."
        )
    return value


def _validate_pypi_specifier(value: str) -> str:
    _reject_control_characters(value)
    if value == "":
        return value
    if not _PYPI_SPECIFIER_RE.match(value):
        raise UnsafeDependencyValueError(
            "Dependency version specifier contains characters that are not "
            "safe for a requirements manifest (only version operators and "
            "version tokens are permitted; whitespace, markers, shell "
            "metacharacters, and path references are rejected)."
        )
    return value


def _render_requirements(
    specification: GenerationSpecification,
    resolved: Sequence[ResolvedDependency],
) -> str:
    """Render lines deterministically; final newline policy: always present."""
    return "".join(f"{dep.name}{dep.specifier}\n" for dep in resolved)


class PythonRequirementsManifestGenerator:
    """
    Deterministic ``requirements.txt`` manifest generator for the ``pypi``
    ecosystem.

    The generator is pure and effectively side-effect free: it performs no
    filesystem, network, subprocess, install, or resolution activity and never
    mutates the specification or the profile configuration.
    """

    ecosystem: str = _ECOSYSTEM_PYPI

    def generate(
        self,
        specification: GenerationSpecification,
        profile_config: Optional[Mapping[str, Any]] = None,
    ) -> Tuple[ManifestArtifact, ...]:
        return generate_manifest_for_ecosystem(
            specification,
            profile_config,
            ecosystem=self.ecosystem,
            validate_name=_validate_pypi_name,
            validate_specifier=_validate_pypi_specifier,
            renderer=_render_requirements,
        )