"""
Sprint 5.4A — Semantic Generation Specification Validator.

Deterministic, read-only validation of a ``GenerationSpecification`` against
the real project context (approved requirements, approved architecture,
approved project plan, selected application template, selected technology
profile).

This validator runs AFTER the Pydantic structural validation performed by the
``GenerationSpecification`` schema (Sprint 5.3A). It answers:

    "Given this project, its approved requirements, approved architecture,
     approved project plan, selected template, and selected technology profile,
     is this GenerationSpecification internally and externally consistent
     enough to be considered generation-ready?"

The validator is intentionally close to pure/read-only logic:

  - It NEVER mutates the specification.
  - It NEVER touches the filesystem.
  - It NEVER calls the network, LLM, or package managers.
  - It NEVER creates or modifies database records.
  - It is fully deterministic: the same
    ``GenerationSpecification + ValidationContext`` always produces the same
    ``ValidationResult``.

Data is supplied to the validator through a detached, deterministic
``ValidationContext`` (no live ORM objects, no lazy-loading). A separate
``build_validation_context`` helper loads that context from the database at the
service/repository layer.

Architecture:

    database/service layer
            |
            v
    ValidationContext (deterministic, ORM-free)
            |
            v
    GenerationSpecificationValidator.validate(spec, context)
            |
            v
    ValidationResult(valid=True, errors=[], warnings=[])
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.architecture import ArchitectureRepository
from app.repositories.plan import PlanRepository
from app.repositories.requirement import RequirementRepository
from app.repositories.template import (
    ApplicationTemplateRepository,
    TechnologyProfileRepository,
)
from app.schemas.generation_specification import GenerationSpecification
from app.services.template import _contains_secret


# =====================================================================
# Validation Error Hierarchy
# =====================================================================

class GenerationSpecificationSemanticValidationError(ValueError):
    """Raised when a GenerationSpecification fails semantic validation."""


class ProjectProvenanceError(GenerationSpecificationSemanticValidationError):
    """Project plan / template / technology profile provenance is invalid."""


class RequirementTraceabilityError(GenerationSpecificationSemanticValidationError):
    """A traceability reference to a requirement is invalid."""


class ArchitectureTraceabilityError(GenerationSpecificationSemanticValidationError):
    """A traceability reference to an architecture object is invalid."""


class ProjectPlanTraceabilityError(GenerationSpecificationSemanticValidationError):
    """A traceability reference to a project-plan task is invalid."""


class ModuleArtifactConsistencyError(GenerationSpecificationSemanticValidationError):
    """Module <-> artifact relationships are inconsistent."""


class ArtifactDependencyGraphError(GenerationSpecificationSemanticValidationError):
    """The artifact dependency graph is invalid (non-DAG, dangling, self)."""


class ArtifactPathSemanticError(GenerationSpecificationSemanticValidationError):
    """Artifact paths are semantically inconsistent."""


class TemplateProfileCompatibilityError(GenerationSpecificationSemanticValidationError):
    """The specification conflicts with the selected template/profile."""


class ExternalDependencyError(GenerationSpecificationSemanticValidationError):
    """An external dependency declaration is unsafe or incompatible."""


class SecretDetectedError(GenerationSpecificationSemanticValidationError):
    """The specification contains secret-like data."""


class GenerationReadinessError(GenerationSpecificationSemanticValidationError):
    """The specification is not sufficiently complete to proceed."""


# =====================================================================
# ValidationResult
# =====================================================================

@dataclass(frozen=True)
class ValidationResult:
    """
    Deterministic outcome of semantic validation.

    ``valid`` is True only when there are no errors. Warnings do not block
    generation but are reported for transparency.
    """
    valid: bool
    errors: Tuple[str, ...] = field(default_factory=tuple)
    warnings: Tuple[str, ...] = field(default_factory=tuple)

    @property
    def error_messages(self) -> List[str]:
        return list(self.errors)

    @property
    def warning_messages(self) -> List[str]:
        return list(self.warnings)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
        }


# =====================================================================
# ValidationContext (deterministic, ORM-free)
# =====================================================================

@dataclass(frozen=True)
class ArchitectureValidationContext:
    """Selected approved architecture for the current project."""
    architecture_id: Optional[str] = None
    version: Optional[int] = None
    status: Optional[str] = None
    component_codes: FrozenSet[str] = frozenset()
    api_codes: FrozenSet[str] = frozenset()
    data_entity_codes: FrozenSet[str] = frozenset()


@dataclass(frozen=True)
class ProjectPlanValidationContext:
    """Selected approved project plan for the current project."""
    plan_id: Optional[str] = None
    version: Optional[int] = None
    status: Optional[str] = None
    task_codes: FrozenSet[str] = frozenset()


@dataclass(frozen=True)
class TemplateValidationContext:
    """Selected application template definition."""
    code: Optional[str] = None
    version: Optional[str] = None
    status: Optional[str] = None
    configuration: Optional[Dict[str, Any]] = None


@dataclass(frozen=True)
class TechnologyProfileValidationContext:
    """Selected technology profile definition."""
    code: Optional[str] = None
    version: Optional[str] = None
    status: Optional[str] = None
    configuration: Optional[Dict[str, Any]] = None


@dataclass(frozen=True)
class ValidationContext:
    """
    Detached, deterministic snapshot of the generation source context.

    Holds only plain, JSON-safe values derived from the database at the
    service layer. No ORM objects are passed into the validator, so pure
    synchronous validation never triggers lazy-loading or
    ``MissingGreenlet`` access.
    """
    project_id: Optional[str] = None
    approved_requirement_codes: FrozenSet[str] = frozenset()
    architecture: ArchitectureValidationContext = field(
        default_factory=ArchitectureValidationContext
    )
    project_plan: ProjectPlanValidationContext = field(
        default_factory=ProjectPlanValidationContext
    )
    template: TemplateValidationContext = field(
        default_factory=TemplateValidationContext
    )
    technology_profile: TechnologyProfileValidationContext = field(
        default_factory=TechnologyProfileValidationContext
    )


# =====================================================================
# Template/Profile compatibility constants (config-driven, generic)
# =====================================================================

# Optional, well-known keys that a template/profile configuration may declare.
# The validator only enforces compatibility rules that are actually
# represented by these keys in the selected definition's configuration. No
# disaster- or FloodShield-specific rules exist.
_REQUIRES_MODULES_KEY = "requires_modules"
_REQUIRES_ARTIFACTS_KEY = "requires_artifacts"
_REQUIRED_ARTIFACT_TYPES_KEY = "required_artifact_types"
_ECOSYSTEMS_KEY = "ecosystems"
_LANGUAGES_KEY = "languages"
_PATH_CONVENTIONS_KEY = "path_conventions"


# =====================================================================
# Secret-value detection (never leaks the matched value)
# =====================================================================

# Patterns that indicate a raw credential payload embedded in free text.
_SECRET_VALUE_PATTERNS = (
    re.compile(r"(?i)(?:api[_-]?key|api[_-]?secret|secret|password|passwd|"
               r"passphrase|access[_-]?token|refresh[_-]?token|auth[_-]?token|"
               r"private[_-]?key|credential)s?\s*[=:]\s*\S+"),
    re.compile(r"(?i)authorization\s*:\s*\S+"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-+/=]+"),
    re.compile(r"\bsk-[A-Za-z0-9]{8,}"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)


def _has_secret_value(data: Any) -> bool:
    """Detect secret-looking values anywhere in an arbitrary structure.

    Never returns or logs the matched value.
    """
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, str) and _has_secret_value(value):
                return True
            if _has_secret_value(value):
                return True
    elif isinstance(data, list):
        for item in data:
            if _has_secret_value(item):
                return True
    elif isinstance(data, str):
        for pattern in _SECRET_VALUE_PATTERNS:
            if pattern.search(data):
                return True
    return False


# =====================================================================
# Path normalization (pure, OS-agnostic, filesystem-free)
# =====================================================================

def _logical_path(path: str) -> str:
    """Normalize an artifact path for logical equality comparison.

    Converts backslashes to forward slashes and strips trailing slashes.
    Does NOT resolve against the real filesystem.
    """
    normalized = path.replace("\\", "/")
    return normalized.rstrip("/")


# =====================================================================
# Deterministic dependency graph check (Kahn's algorithm)
# =====================================================================

def _find_dependency_cycle(
    adjacency: Dict[str, List[str]],
) -> Optional[List[str]]:
    """Return a representative cycle as a list of node codes, or None.

    Uses Kahn's algorithm (topological sort). If a cycle exists, the returned
    list is a deterministic path through it starting at a node on the cycle.
    """
    in_degree: Dict[str, int] = {node: 0 for node in adjacency}
    for node, neighbors in adjacency.items():
        for neighbor in neighbors:
            if neighbor in in_degree:
                in_degree[neighbor] += 1

    queue: List[str] = [
        node for node, degree in in_degree.items() if degree == 0
    ]
    visited_count = 0

    while queue:
        current = queue.pop(0)
        visited_count += 1
        for neighbor in adjacency.get(current, []):
            if neighbor in in_degree:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

    if visited_count == len(in_degree):
        return None

    remaining = [
        node for node, degree in in_degree.items() if degree > 0
    ]
    remaining_set = set(remaining)
    start = sorted(remaining)[0]

    cycle: List[str] = []
    seen: set[str] = set()
    current = start
    while current not in seen:
        seen.add(current)
        cycle.append(current)
        next_node = next(
            (n for n in adjacency.get(current, []) if n in remaining_set),
            None,
        )
        if next_node is None:
            break
        current = next_node
    return cycle


# =====================================================================
# GenerationSpecificationValidator
# =====================================================================

class GenerationSpecificationValidator:
    """
    Deterministic, read-only semantic validator for GenerationSpecification.

    The core ``validate`` method is pure: it inspects a specification plus a
    detached ``ValidationContext`` and returns a ``ValidationResult``. It
    never modifies the specification and never touches the database or
    filesystem.
    """

    def validate(
        self,
        spec: GenerationSpecification,
        context: ValidationContext,
    ) -> ValidationResult:
        errors: List[str] = []
        warnings: List[str] = []

        self._validate_project_provenance(spec, context, errors)
        self._collect_traceability_errors(spec, context, errors)
        self._validate_module_artifact_consistency(spec, errors, warnings)
        self._validate_dependency_graph(spec, errors)
        self._validate_artifact_paths(spec, errors)
        self._validate_template_profile_compatibility(spec, context, errors)
        self._validate_external_dependencies(spec, context, errors)
        self._validate_secret_safety(spec, errors)
        self._validate_readiness(spec, context, errors)

        return ValidationResult(
            valid=not errors,
            errors=tuple(errors),
            warnings=tuple(warnings),
        )

    # =================================================================
    # 4. Source provenance
    # =================================================================

    def _validate_project_provenance(
        self,
        spec: GenerationSpecification,
        context: ValidationContext,
        errors: List[str],
    ) -> None:
        plan_prov = spec.project_plan_provenance
        plan_ctx = context.project_plan

        # Project plan provenance.
        if plan_prov is not None:
            if plan_ctx.plan_id is None:
                errors.append(
                    "Project plan provenance present but no project plan "
                    "context is selected for this project."
                )
            else:
                if plan_prov.project_plan_id:
                    if plan_prov.project_plan_id != plan_ctx.plan_id:
                        errors.append(
                            "Project plan provenance references a project plan "
                            "that does not belong to the current project."
                        )
                if plan_prov.project_plan_version:
                    if str(plan_prov.project_plan_version).strip() != str(
                        plan_ctx.version
                    ).strip():
                        errors.append(
                            "Project plan provenance version does not match "
                            "the selected approved project plan version."
                        )
                if plan_ctx.status != "APPROVED":
                    errors.append(
                        "Project plan is not APPROVED; it is not a valid "
                        "generation source."
                    )
                for task_code in (plan_prov.task_codes or []):
                    if task_code not in plan_ctx.task_codes:
                        errors.append(
                            f"Project plan provenance references task "
                            f"'{task_code}' that is not present in the "
                            f"selected approved project plan."
                        )
        elif plan_ctx.plan_id is not None:
            errors.append(
                "A project plan is selected but the specification has no "
                "project plan provenance."
            )

        # Template provenance.
        tpl_prov = spec.template_provenance
        tpl_ctx = context.template
        if tpl_ctx.code is not None:
            if tpl_prov is None:
                errors.append(
                    "An application template is selected but the "
                    "specification has no template provenance."
                )
            else:
                if tpl_prov.template_code != tpl_ctx.code:
                    errors.append(
                        "Template provenance code does not match the selected "
                        "application template."
                    )
                if tpl_prov.template_version != tpl_ctx.version:
                    errors.append(
                        "Template provenance version does not match the "
                        "selected application template version."
                    )
                if tpl_ctx.status != "ACTIVE":
                    errors.append(
                        "Selected application template is not ACTIVE."
                    )
        if tpl_prov is not None and tpl_ctx.code is None:
            errors.append(
                "Template provenance present but no application template is "
                "selected in context."
            )

        # Technology profile provenance.
        prof_prov = spec.technology_profile_provenance
        prof_ctx = context.technology_profile
        if prof_ctx.code is not None:
            if prof_prov is None:
                errors.append(
                    "A technology profile is selected but the specification "
                    "has no technology profile provenance."
                )
            else:
                if prof_prov.technology_profile_code != prof_ctx.code:
                    errors.append(
                        "Technology profile provenance code does not match "
                        "the selected technology profile."
                    )
                if prof_prov.technology_profile_version != prof_ctx.version:
                    errors.append(
                        "Technology profile provenance version does not match "
                        "the selected technology profile version."
                    )
                if prof_ctx.status != "ACTIVE":
                    errors.append(
                        "Selected technology profile is not ACTIVE."
                    )
        if prof_prov is not None and prof_ctx.code is None:
            errors.append(
                "Technology profile provenance present but no technology "
                "profile is selected in context."
            )

    # =================================================================
    # 5-7. Traceability (requirements, architecture, project plan)
    # =================================================================

    def _collect_traceability_errors(
        self,
        spec: GenerationSpecification,
        context: ValidationContext,
        errors: List[str],
    ) -> None:
        for location, trace in self._iter_traceability(spec):
            self._validate_requirement_traceability(
                trace.requirement_codes, location, context, errors
            )
            self._validate_architecture_traceability(
                trace.architecture_component_codes,
                trace.architecture_api_codes,
                trace.architecture_data_entity_codes,
                location,
                context,
                errors,
            )
            self._validate_plan_traceability(
                trace.task_codes, location, context, errors
            )

    @staticmethod
    def _iter_traceability(
        spec: GenerationSpecification,
    ) -> Sequence[Tuple[str, Any]]:
        refs: List[Tuple[str, Any]] = []
        if spec.traceability is not None:
            refs.append(("specification-level", spec.traceability))
        for module in spec.modules:
            if module.traceability is not None:
                refs.append((f"module '{module.code}'", module.traceability))
        for artifact in spec.artifacts:
            if artifact.traceability is not None:
                refs.append((f"artifact '{artifact.code}'", artifact.traceability))
        return refs

    def _validate_requirement_traceability(
        self,
        codes: Optional[List[str]],
        location: str,
        context: ValidationContext,
        errors: List[str],
    ) -> None:
        if codes is None:
            return
        for code in codes:
            if code not in context.approved_requirement_codes:
                errors.append(
                    f"Requirement traceability at {location} references "
                    f"requirement '{code}' that is not an approved requirement "
                    f"of the current project."
                )

    def _validate_architecture_traceability(
        self,
        component_codes: Optional[List[str]],
        api_codes: Optional[List[str]],
        entity_codes: Optional[List[str]],
        location: str,
        context: ValidationContext,
        errors: List[str],
    ) -> None:
        arch_ctx = context.architecture
        if arch_ctx.architecture_id is None and (
            component_codes or api_codes or entity_codes
        ):
            errors.append(
                f"Architecture traceability at {location} is present but no "
                f"approved architecture is selected for the current project."
            )
            return
        if arch_ctx.status != "APPROVED":
            errors.append(
                f"Selected architecture used at {location} is not APPROVED."
            )
            return

        for code in (component_codes or []):
            if code not in arch_ctx.component_codes:
                errors.append(
                    f"Architecture component traceability at {location} "
                    f"references component '{code}' that is not in the "
                    f"selected approved architecture."
                )
        for code in (api_codes or []):
            if code not in arch_ctx.api_codes:
                errors.append(
                    f"Architecture API traceability at {location} references "
                    f"API '{code}' that is not in the selected approved "
                    f"architecture."
                )
        for code in (entity_codes or []):
            if code not in arch_ctx.data_entity_codes:
                errors.append(
                    f"Architecture data-entity traceability at {location} "
                    f"references data entity '{code}' that is not in the "
                    f"selected approved architecture."
                )

    def _validate_plan_traceability(
        self,
        codes: Optional[List[str]],
        location: str,
        context: ValidationContext,
        errors: List[str],
    ) -> None:
        if codes is None:
            return
        plan_ctx = context.project_plan
        if plan_ctx.plan_id is None:
            errors.append(
                f"Project-plan traceability at {location} is present but no "
                f"approved project plan is selected for the current project."
            )
            return
        if plan_ctx.status != "APPROVED":
            errors.append(
                f"Selected project plan used at {location} is not APPROVED."
            )
            return
        for code in codes:
            if code not in plan_ctx.task_codes:
                errors.append(
                    f"Project-plan traceability at {location} references task "
                    f"'{code}' that is not present in the selected approved "
                    f"project plan."
                )

    # =================================================================
    # 8. Module <-> Artifact consistency
    # =================================================================

    def _validate_module_artifact_consistency(
        self,
        spec: GenerationSpecification,
        errors: List[str],
        warnings: List[str],
    ) -> None:
        module_codes = [m.code for m in spec.modules]
        seen_modules: set[str] = set()
        for code in module_codes:
            if code in seen_modules:
                errors.append(f"Duplicate module code: '{code}'.")
            seen_modules.add(code)

        module_set = set(module_codes)
        for artifact in spec.artifacts:
            if artifact.module_code is not None:
                if artifact.module_code not in module_set:
                    errors.append(
                        f"Artifact '{artifact.code}' references nonexistent "
                        f"module '{artifact.module_code}'."
                    )

        artifacts_per_module: Dict[str, int] = {}
        for artifact in spec.artifacts:
            if artifact.module_code is not None:
                artifacts_per_module[artifact.module_code] = (
                    artifacts_per_module.get(artifact.module_code, 0) + 1
                )
            else:
                warnings.append(
                    f"Artifact '{artifact.code}' is not assigned to any module."
                )

        for module in spec.modules:
            if artifacts_per_module.get(module.code, 0) == 0:
                warnings.append(
                    f"Module '{module.code}' has no artifacts assigned."
                )

    # =================================================================
    # 9. Artifact dependency graph
    # =================================================================

    def _validate_dependency_graph(
        self,
        spec: GenerationSpecification,
        errors: List[str],
    ) -> None:
        artifact_codes = [a.code for a in spec.artifacts]
        code_set = set(artifact_codes)
        adjacency: Dict[str, List[str]] = {code: [] for code in artifact_codes}

        for artifact in spec.artifacts:
            for dep in (artifact.dependencies or []):
                source = dep.source_artifact_code
                target = dep.target_artifact_code
                if source not in code_set:
                    errors.append(
                        f"Dependency source '{source}' does not match any "
                        f"artifact in the specification."
                    )
                    continue
                if target not in code_set:
                    errors.append(
                        f"Dependency target '{target}' (declared by "
                        f"'{source}') does not match any artifact in the "
                        f"specification."
                    )
                    continue
                if source == target:
                    errors.append(
                        f"Self-dependency detected: artifact '{source}'."
                    )
                    continue
                adjacency[source].append(target)

        cycle = _find_dependency_cycle(adjacency)
        if cycle is not None:
            errors.append(
                "Circular dependency detected among artifacts: "
                + " -> ".join(cycle)
            )

    # =================================================================
    # 10. Artifact path semantics
    # =================================================================

    def _validate_artifact_paths(
        self,
        spec: GenerationSpecification,
        errors: List[str],
    ) -> None:
        path_owner: Dict[str, str] = {}
        for artifact in spec.artifacts:
            logical = _logical_path(artifact.path)
            if logical in path_owner:
                errors.append(
                    f"Artifact '{artifact.code}' resolves to the same logical "
                    f"path as artifact '{path_owner[logical]}': "
                    f"'{logical}'."
                )
            else:
                path_owner[logical] = artifact.code

    # =================================================================
    # 11. Template/Profile compatibility
    # =================================================================

    def _validate_template_profile_compatibility(
        self,
        spec: GenerationSpecification,
        context: ValidationContext,
        errors: List[str],
    ) -> None:
        tpl_cfg = context.template.configuration or {}
        prof_cfg = context.technology_profile.configuration or {}

        # Template-driven structural requirements (only if declared).
        if tpl_cfg.get(_REQUIRES_MODULES_KEY) is True and not spec.modules:
            errors.append(
                "The selected template requires at least one module, but the "
                "specification declares none."
            )
        if tpl_cfg.get(_REQUIRES_ARTIFACTS_KEY) is True and not spec.artifacts:
            errors.append(
                "The selected template requires at least one artifact, but "
                "the specification declares none."
            )
        required_types = tpl_cfg.get(_REQUIRED_ARTIFACT_TYPES_KEY)
        if isinstance(required_types, list):
            present_types = {a.artifact_type for a in spec.artifacts}
            for atype in required_types:
                if atype not in present_types:
                    errors.append(
                        f"The selected template requires an artifact of type "
                        f"'{atype}', but none is declared."
                    )

        # Profile-driven ecosystem/language compatibility (only if declared).
        ecosystems = prof_cfg.get(_ECOSYSTEMS_KEY)
        if isinstance(ecosystems, list):
            for dep in (spec.external_dependencies or []):
                if dep.ecosystem and dep.ecosystem not in {
                    str(e).strip().lower() for e in ecosystems
                }:
                    errors.append(
                        f"External dependency '{dep.name}' declares unsupported "
                        f"ecosystem '{dep.ecosystem}' for the selected "
                        f"technology profile."
                    )

        languages = prof_cfg.get(_LANGUAGES_KEY)
        if isinstance(languages, list):
            allowed = {str(l).strip().lower() for l in languages}
            for artifact in spec.artifacts:
                if artifact.language and artifact.language.strip().lower() not in allowed:
                    errors.append(
                        f"Artifact '{artifact.code}' declares language "
                        f"'{artifact.language}' that is not supported by the "
                        f"selected technology profile."
                    )

        # Artifact role <-> path convention (only if the profile/template
        # contract declares one). Not present in current configs, so this is
        # effectively a no-op unless explicitly declared.
        conventions = (tpl_cfg or prof_cfg).get(_PATH_CONVENTIONS_KEY)
        if isinstance(conventions, dict):
            for artifact in spec.artifacts:
                rule = conventions.get(artifact.artifact_type)
                if isinstance(rule, dict) and rule.get("prefix"):
                    prefix = str(rule["prefix"])
                    if not _logical_path(artifact.path).startswith(
                        _logical_path(prefix)
                    ):
                        errors.append(
                            f"Artifact '{artifact.code}' of role "
                            f"'{artifact.artifact_type}' must have a path under "
                            f"'{prefix}', but '{artifact.path}' is not."
                        )

    # =================================================================
    # 12. External dependencies
    # =================================================================

    def _validate_external_dependencies(
        self,
        spec: GenerationSpecification,
        context: ValidationContext,
        errors: List[str],
    ) -> None:
        for dep in (spec.external_dependencies or []):
            name = dep.name
            if not name or not name.strip():
                errors.append(
                    "An external dependency has an empty package name."
                )
                continue
            if self._is_executable_like_name(name):
                errors.append(
                    f"External dependency name '{name}' looks like an "
                    f"executable statement, script, or URL; only inert "
                    f"declarative package names are allowed."
                )

    @staticmethod
    def _is_executable_like_name(name: str) -> bool:
        lowered = name.strip().lower()
        if not lowered:
            return True
        if re.search(r"[;&|`$><]", lowered):
            return True
        if " " in lowered:
            return True
        if lowered.startswith("-"):
            return True
        if "://" in lowered or "/" in lowered or "\\" in lowered:
            return True
        if lowered.startswith(("pip install", "npm install", "pipenv",
                               "poetry", "go get", "gem install",
                               "cargo install")):
            return True
        return False

    # =================================================================
    # 13. Secret safety
    # =================================================================

    def _validate_secret_safety(
        self,
        spec: GenerationSpecification,
        errors: List[str],
    ) -> None:
        payload = spec.model_dump(mode="json")
        if _contains_secret(payload):
            errors.append(
                "The generation specification contains secret-like "
                "configuration (API keys, passwords, tokens, or credentials)."
            )
        if _has_secret_value(payload):
            errors.append(
                "The generation specification contains secret-like values "
                "(credentials, tokens, or authorization material)."
            )

    # =================================================================
    # 14. Generation readiness
    # =================================================================

    def _validate_readiness(
        self,
        spec: GenerationSpecification,
        context: ValidationContext,
        errors: List[str],
    ) -> None:
        if spec.application is None:
            errors.append("Generation specification has no application metadata.")
            return

        if not spec.application.code or not spec.application.name:
            errors.append(
                "Application metadata is missing its code or name."
            )

        # Structural requirements demanded by the selected template.
        tpl_cfg = context.template.configuration or {}
        if tpl_cfg.get(_REQUIRES_MODULES_KEY) is True and not spec.modules:
            errors.append(
                "Generation is not ready: the selected template requires at "
                "least one module but none is declared."
            )
        if tpl_cfg.get(_REQUIRES_ARTIFACTS_KEY) is True and not spec.artifacts:
            errors.append(
                "Generation is not ready: the selected template requires at "
                "least one artifact but none is declared."
            )

        # Every artifact must have a valid path.
        for artifact in spec.artifacts:
            if not artifact.path or not artifact.path.strip():
                errors.append(
                    f"Generation is not ready: artifact '{artifact.code}' has "
                    f"no path."
                )


# =====================================================================
# Module-level singleton
# =====================================================================

generation_specification_validator = GenerationSpecificationValidator()


# =====================================================================
# Database context loader (service/repository layer)
# =====================================================================

async def build_validation_context(
    db: AsyncSession,
    project_id: uuid.UUID,
    *,
    plan_id: Optional[uuid.UUID] = None,
    architecture_id: Optional[uuid.UUID] = None,
    template_id: Optional[uuid.UUID] = None,
    technology_profile_id: Optional[uuid.UUID] = None,
) -> ValidationContext:
    """
    Load a detached, deterministic ``ValidationContext`` from the database.

    This is the boundary between the database layer and the pure validator.
    It resolves, scoped to ``project_id``:

      - the approved requirements of the project,
      - the selected (or first approved) architecture,
      - the selected (or latest) approved project plan,
      - the selected template and technology profile.

    Returns a plain data context; no ORM objects leak into the validator.
    """
    requirement_repo = RequirementRepository()
    architecture_repo = ArchitectureRepository()
    plan_repo = PlanRepository()
    template_repo = ApplicationTemplateRepository()
    profile_repo = TechnologyProfileRepository()

    approved_requirement_codes: set[str] = set()
    reqs = await requirement_repo.list_for_project(
        db, project_id=project_id, status_filter="APPROVED"
    )
    for req in reqs:
        approved_requirement_codes.add(req.requirement_code)

    architecture = None
    if architecture_id is not None:
        candidate = await architecture_repo.get_by_id(
            db, project_id, architecture_id
        )
        if candidate is not None and candidate.status == "APPROVED":
            architecture = candidate
    else:
        archs = await architecture_repo.list_for_project(db, project_id)
        approved = [a for a in archs if a.status == "APPROVED"]
        if approved:
            architecture = approved[0]

    arch_ctx = ArchitectureValidationContext()
    if architecture is not None:
        arch_ctx = ArchitectureValidationContext(
            architecture_id=str(architecture.id),
            version=architecture.version,
            status=architecture.status,
            component_codes=frozenset(
                c.component_code for c in architecture.components
            ),
            api_codes=frozenset(a.api_code for a in architecture.apis),
            data_entity_codes=frozenset(
                e.entity_code for e in architecture.data_entities
            ),
        )

    plan = None
    if plan_id is not None:
        candidate = await plan_repo.get_plan_by_id(db, project_id, plan_id)
        if candidate is not None and candidate.status == "APPROVED":
            plan = candidate
    else:
        latest = await plan_repo.get_latest_plan(db, project_id)
        if latest is not None and latest.status == "APPROVED":
            plan = latest

    plan_ctx = ProjectPlanValidationContext()
    if plan is not None:
        plan_ctx = ProjectPlanValidationContext(
            plan_id=str(plan.id),
            version=plan.version,
            status=plan.status,
            task_codes=frozenset(t.task_code for t in plan.tasks),
        )

    template = None
    if template_id is not None:
        template = await template_repo.get_by_id(db, template_id)
    tpl_ctx = TemplateValidationContext()
    if template is not None:
        tpl_ctx = TemplateValidationContext(
            code=template.code,
            version=template.version,
            status=template.status,
            configuration=template.configuration or {},
        )

    profile = None
    if technology_profile_id is not None:
        profile = await profile_repo.get_by_id(db, technology_profile_id)
    prof_ctx = TechnologyProfileValidationContext()
    if profile is not None:
        prof_ctx = TechnologyProfileValidationContext(
            code=profile.code,
            version=profile.version,
            status=profile.status,
            configuration=profile.configuration or {},
        )

    return ValidationContext(
        project_id=str(project_id),
        approved_requirement_codes=frozenset(approved_requirement_codes),
        architecture=arch_ctx,
        project_plan=plan_ctx,
        template=tpl_ctx,
        technology_profile=prof_ctx,
    )


async def validate_specification_against_database(
    db: AsyncSession,
    spec: GenerationSpecification,
    project_id: uuid.UUID,
    *,
    plan_id: Optional[uuid.UUID] = None,
    architecture_id: Optional[uuid.UUID] = None,
    template_id: Optional[uuid.UUID] = None,
    technology_profile_id: Optional[uuid.UUID] = None,
) -> ValidationResult:
    """Load the database context and run semantic validation (read-only)."""
    context = await build_validation_context(
        db,
        project_id,
        plan_id=plan_id,
        architecture_id=architecture_id,
        template_id=template_id,
        technology_profile_id=technology_profile_id,
    )
    return generation_specification_validator.validate(spec, context)
