"""
GenerationSpecification domain contract schemas.

Defines the structured, validated, deterministic, serializable contract
that a future AI generation agent will produce and a future scaffolding
engine will consume.

This module is a pure domain/schema contract. It does NOT:
  - execute code or shell commands
  - access the filesystem
  - make network calls
  - generate UUIDs or timestamps
  - persist to a database

All validation is deterministic: identical input always produces the same
validation result.
"""
import json
import re
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# =====================================================================
# Validation Errors
# =====================================================================

class GenerationSpecificationError(ValueError):
    """Raised when a GenerationSpecification fails validation."""


class ModuleCodeDuplicateError(GenerationSpecificationError):
    """Raised when module codes are not unique within a specification."""


class ArtifactCodeDuplicateError(GenerationSpecificationError):
    """Raised when artifact codes are not unique within a specification."""


class ArtifactPathDuplicateError(GenerationSpecificationError):
    """Raised when artifact paths are not unique within a specification."""


class ArtifactModuleReferenceError(GenerationSpecificationError):
    """Raised when an artifact references a nonexistent module code."""


class ArtifactSelfDependencyError(GenerationSpecificationError):
    """Raised when an artifact depends on itself."""


class CircularDependencyError(GenerationSpecificationError):
    """Raised when artifact dependencies form a cycle."""


class ArtifactDependencyTargetError(GenerationSpecificationError):
    """Raised when an artifact dependency targets a nonexistent artifact."""


class ArtifactPathSafetyError(GenerationSpecificationError):
    """Raised when an artifact path is unsafe (absolute, traversal, null byte)."""


class SecretDetectedError(GenerationSpecificationError):
    """Raised when the specification contains secret-like keys."""


class SchemaVersionError(GenerationSpecificationError):
    """Raised when the specification schema version is unsupported."""


class IdentifierPatternError(GenerationSpecificationError):
    """Raised when an identifier does not match the required pattern."""


# =====================================================================
# Identifier Patterns
# =====================================================================

# Strict identifier: lowercase alphanumeric and underscores only.
_STRICT_IDENTIFIER_RE = re.compile(r"^[a-z][a-z0-9_]*$")

# Module code: allows hyphens in addition to underscores.
_MODULE_CODE_RE = re.compile(r"^[a-z][a-z0-9_-]*$")

# Artifact path: relative paths with forward slashes.
_ARTIFACT_PATH_RE = re.compile(
    r"^[a-zA-Z0-9][a-zA-Z0-9._\-/]*$"
)

# Secret-bearing key hints (lowercased, hyphens normalized to underscores).
_SECRET_KEY_HINTS = frozenset({
    "apikey",
    "api_key",
    "api_secret",
    "secret",
    "secrets",
    "password",
    "passwd",
    "passphrase",
    "token",
    "access_token",
    "refresh_token",
    "auth_token",
    "credential",
    "credentials",
    "private_key",
    "privatekey",
    "secret_key",
    "secretkey",
})

# Supported schema versions.
_SUPPORTED_SCHEMA_VERSIONS = frozenset({"1.0"})


# =====================================================================
# 1. Application Metadata
# =====================================================================

class ApplicationMetadata(BaseModel):
    """
    Metadata for a generated application.

    Describes the application identity without containing any
    disaster-specific business logic or secrets.
    """
    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Human-readable application name.",
    )
    description: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="Brief application description.",
    )
    code: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Machine-readable application code (lowercase, hyphens).",
    )
    version: str = Field(
        ...,
        min_length=1,
        max_length=50,
        description="Application version string.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "Incident Management System",
                    "description": "A web application for managing disaster incidents.",
                    "code": "incident-management",
                    "version": "1.0",
                }
            ]
        }
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Application name must not be empty or whitespace-only.")
        return v

    @field_validator("code")
    @classmethod
    def validate_code(cls, v: str) -> str:
        v = v.strip().lower()
        if not v:
            raise ValueError("Application code must not be empty or whitespace-only.")
        if not _MODULE_CODE_RE.match(v):
            raise ValueError(
                "Application code must match pattern ^[a-z][a-z0-9_-]*$ "
                "(lowercase alphanumeric, hyphens, underscores)."
            )
        return v


# =====================================================================
# 2. Module Specification
# =====================================================================

class ModuleSpecification(BaseModel):
    """
    Specification for a logical generated application module.

    Modules are the primary organizational units of the generated
    application. Each module has a stable machine-readable code that
    must be unique within a single GenerationSpecification.
    """
    code: str = Field(
        ...,
        min_length=1,
        max_length=50,
        description="Unique module code within this specification.",
    )
    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Human-readable module name.",
    )
    description: Optional[str] = Field(
        None,
        max_length=1000,
        description="Module purpose or description.",
    )
    module_type: Optional[str] = Field(
        None,
        max_length=100,
        description="Optional module category (e.g. BACKEND, FRONTEND, SERVICE).",
    )
    traceability: Optional["TraceabilityReference"] = Field(
        None,
        description="Traceability back to source requirements, architecture, or tasks.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "code": "auth",
                    "name": "Authentication",
                    "description": "Login and access control.",
                    "module_type": "BACKEND",
                }
            ]
        }
    )

    @field_validator("code")
    @classmethod
    def validate_code(cls, v: str) -> str:
        v = v.strip().lower()
        if not v:
            raise ValueError("Module code must not be empty or whitespace-only.")
        if not _MODULE_CODE_RE.match(v):
            raise ValueError(
                "Module code must match pattern ^[a-z][a-z0-9_-]*$ "
                "(lowercase alphanumeric, hyphens, underscores)."
            )
        return v

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Module name must not be empty or whitespace-only.")
        return v


# =====================================================================
# 3. Traceability Reference
# =====================================================================

class TraceabilityReference(BaseModel):
    """
    Reusable traceability reference linking specification entities to
    their planning and architecture provenance.

    Supports the chain:
        Requirement -> Architecture Component -> Project Task -> Module -> Artifact

    All references are codes/identifiers, not resolved database objects.
    """
    requirement_codes: Optional[List[str]] = Field(
        None,
        description="Traceability to source requirements by requirement_code.",
    )
    architecture_component_codes: Optional[List[str]] = Field(
        None,
        description="Traceability to architecture components by component_code.",
    )
    architecture_api_codes: Optional[List[str]] = Field(
        None,
        description="Traceability to architecture APIs by api_code.",
    )
    architecture_data_entity_codes: Optional[List[str]] = Field(
        None,
        description="Traceability to architecture data entities by entity_code.",
    )
    task_codes: Optional[List[str]] = Field(
        None,
        description="Traceability to project plan tasks by task_code.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "requirement_codes": ["REQ-001", "REQ-002"],
                    "architecture_component_codes": ["AUTH-SERVICE"],
                    "task_codes": ["TASK-001"],
                }
            ]
        }
    )

    @field_validator("requirement_codes", "architecture_component_codes",
                     "architecture_api_codes", "architecture_data_entity_codes",
                     "task_codes", mode="before")
    @classmethod
    def validate_code_list(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return None
        if not isinstance(v, list):
            raise ValueError("Traceability code list must be a list.")
        cleaned = []
        for item in v:
            if not isinstance(item, str):
                raise ValueError(
                    "Traceability codes must be non-empty strings."
                )
            s = item.strip()
            if not s:
                raise ValueError(
                    "Traceability codes must not be empty or whitespace-only."
                )
            cleaned.append(s)
        return cleaned


# =====================================================================
# 4. Dependency Schemas
# =====================================================================

class ArtifactDependency(BaseModel):
    """
    Represents a dependency between two artifacts within the specification.

    Source depends on Target. For example, if source is "incident_service.py"
    and target is "incident_model.py", then the service depends on the model.
    """
    source_artifact_code: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="The artifact code that has the dependency.",
    )
    target_artifact_code: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="The artifact code that is depended upon.",
    )
    dependency_type: Optional[str] = Field(
        None,
        max_length=100,
        description="Optional dependency type (e.g. IMPORT, CONFIGURATION).",
    )
    description: Optional[str] = Field(
        None,
        max_length=500,
        description="Description of the dependency relationship.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "source_artifact_code": "incident_service",
                    "target_artifact_code": "incident_model",
                    "dependency_type": "IMPORT",
                }
            ]
        }
    )

    @field_validator("source_artifact_code", "target_artifact_code")
    @classmethod
    def validate_artifact_code_ref(cls, v: str) -> str:
        v = v.strip().lower()
        if not v:
            raise ValueError("Dependency artifact code must not be empty.")
        return v

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.strip()
            if not v:
                return None
        return v


# =====================================================================
# 5. External Package Dependency
# =====================================================================

class ExternalPackageDependency(BaseModel):
    """
    Represents an external technology/package dependency.

    This is an inert reference to an external package, NOT an executable
    install command. It identifies what external packages the generated
    application requires.
    """
    name: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Package name (e.g. fastapi, pydantic, sqlalchemy).",
    )
    version_constraint: Optional[str] = Field(
        None,
        max_length=100,
        description="Optional version constraint (e.g. >=2.0, ~=1.5).",
    )
    ecosystem: Optional[str] = Field(
        None,
        max_length=50,
        description="Package ecosystem (e.g. pypi, npm, cargo).",
    )
    description: Optional[str] = Field(
        None,
        max_length=500,
        description="Purpose of this external dependency.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "fastapi",
                    "version_constraint": ">=0.100.0",
                    "ecosystem": "pypi",
                    "description": "Web framework.",
                }
            ]
        }
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Package name must not be empty or whitespace-only.")
        return v


# =====================================================================
# 6. Artifact Specification
# =====================================================================

class ArtifactSpecification(BaseModel):
    """
    Specification for a single generated software artifact/file.

    An artifact represents a file or resource that the future scaffolding
    engine will create. This schema is inert metadata; it does NOT write,
    read, or execute anything on the filesystem.
    """
    code: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Stable unique artifact code within this specification.",
    )
    path: str = Field(
        ...,
        min_length=1,
        max_length=500,
        description="Relative filesystem path where the artifact will be created.",
    )
    artifact_type: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description=(
            "Artifact classification. "
            "One of: SOURCE, CONFIGURATION, DATABASE, API, TEST, DOCUMENTATION."
        ),
    )
    description: Optional[str] = Field(
        None,
        max_length=1000,
        description="Purpose or description of the artifact.",
    )
    module_code: Optional[str] = Field(
        None,
        max_length=50,
        description="Module code this artifact belongs to (must exist in specification).",
    )
    language: Optional[str] = Field(
        None,
        max_length=50,
        description="Programming language (e.g. python, typescript, sql).",
    )
    purpose: Optional[str] = Field(
        None,
        max_length=500,
        description="Functional purpose of the artifact within the module.",
    )
    traceability: Optional[TraceabilityReference] = Field(
        None,
        description="Traceability back to source requirements or tasks.",
    )
    configuration: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "Optional inert configuration metadata for the artifact "
            "(e.g. file-specific settings). Must be JSON-serializable "
            "and must not contain secrets."
        ),
    )
    dependencies: Optional[List[ArtifactDependency]] = Field(
        None,
        description="Dependencies from this artifact to other artifacts.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "code": "incident_service",
                    "path": "backend/app/services/incident.py",
                    "artifact_type": "SOURCE",
                    "description": "Incident business logic service.",
                    "module_code": "incidents",
                    "language": "python",
                }
            ]
        }
    )

    @field_validator("code")
    @classmethod
    def validate_code(cls, v: str) -> str:
        v = v.strip().lower()
        if not v:
            raise ValueError("Artifact code must not be empty or whitespace-only.")
        if not _STRICT_IDENTIFIER_RE.match(v):
            raise ValueError(
                "Artifact code must match pattern ^[a-z][a-z0-9_]*$ "
                "(lowercase alphanumeric and underscores only)."
            )
        return v

    @field_validator("path")
    @classmethod
    def validate_path(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Artifact path must not be empty or whitespace-only.")
        if "\x00" in v:
            raise ValueError("Artifact path must not contain null bytes.")

        normalized = v.replace("\\", "/")

        if normalized.startswith("/"):
            raise ValueError(
                "Artifact path must be a relative path (must not start with '/')."
            )

        segments = normalized.split("/")
        if "." in segments or ".." in segments:
            raise ValueError(
                "Artifact path must not contain '.' or '..' segments."
            )

        if re.match(r"^[a-zA-Z]:", normalized):
            raise ValueError(
                "Artifact path must not be an absolute Windows path."
            )

        if normalized.startswith("//"):
            raise ValueError(
                "Artifact path must not be a UNC path (starting with '//')."
            )

        for segment in segments:
            if segment.endswith("."):
                raise ValueError(
                    "Artifact path segments must not end with a dot."
                )

        return v

    @field_validator("artifact_type")
    @classmethod
    def validate_artifact_type(cls, v: str) -> str:
        v = v.strip().upper()
        if not v:
            raise ValueError("Artifact type must not be empty or whitespace-only.")
        allowed = {"SOURCE", "CONFIGURATION", "DATABASE", "API", "TEST", "DOCUMENTATION"}
        if v not in allowed:
            raise ValueError(
                f"Artifact type must be one of: {', '.join(sorted(allowed))}."
            )
        return v

    @field_validator("configuration", mode="before")
    @classmethod
    def validate_configuration(cls, v: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if v is None:
            return None
        if not isinstance(v, dict):
            raise ValueError("Artifact configuration must be a JSON object (dict).")
        try:
            json.dumps(v)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "Artifact configuration must be JSON-serializable."
            ) from exc
        if _contains_secret(v):
            raise ValueError(
                "Artifact configuration must not contain secrets such as API "
                "keys, passwords, tokens, or credentials."
            )
        return v

    @field_validator("description", "purpose")
    @classmethod
    def validate_optional_text(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.strip()
            if not v:
                return None
        return v


# =====================================================================
# 7. Provenance Reference Schemas
# =====================================================================

class TemplateProvenance(BaseModel):
    """
    Reference to the ApplicationTemplate that informed this specification.
    This is provenance metadata, not a duplicated template configuration.
    """
    template_code: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Stable template code identifier.",
    )
    template_version: str = Field(
        ...,
        min_length=1,
        max_length=50,
        description="Template version at the time of specification generation.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "template_code": "disaster-response-web",
                    "template_version": "1.0",
                }
            ]
        }
    )

    @field_validator("template_code")
    @classmethod
    def validate_template_code(cls, v: str) -> str:
        v = v.strip().lower()
        if not v:
            raise ValueError("Template code must not be empty or whitespace-only.")
        return v

    @field_validator("template_version")
    @classmethod
    def validate_template_version(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError(
                "Template version must not be empty or whitespace-only."
            )
        return v


class TechnologyProfileProvenance(BaseModel):
    """
    Reference to the TechnologyProfile that informed this specification.
    This is provenance metadata, not a duplicated profile configuration.
    """
    technology_profile_code: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Stable technology profile code identifier.",
    )
    technology_profile_version: str = Field(
        ...,
        min_length=1,
        max_length=50,
        description=(
            "Technology profile version at the time of specification generation."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "technology_profile_code": "react-fastapi-postgresql",
                    "technology_profile_version": "1.0",
                }
            ]
        }
    )

    @field_validator("technology_profile_code")
    @classmethod
    def validate_profile_code(cls, v: str) -> str:
        v = v.strip().lower()
        if not v:
            raise ValueError(
                "Technology profile code must not be empty or whitespace-only."
            )
        return v

    @field_validator("technology_profile_version")
    @classmethod
    def validate_profile_version(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError(
                "Technology profile version must not be empty or whitespace-only."
            )
        return v


class ProjectPlanProvenance(BaseModel):
    """
    Reference to the ProjectPlan that motivated this specification.
    Provides traceability without embedding the full plan.
    """
    project_plan_id: Optional[str] = Field(
        None,
        max_length=200,
        description="Optional project plan identifier (code or UUID string).",
    )
    project_plan_version: Optional[str] = Field(
        None,
        max_length=50,
        description="Optional project plan version.",
    )
    task_codes: Optional[List[str]] = Field(
        None,
        description="Task codes from the plan that drove this specification.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "project_plan_id": "plan-001",
                    "project_plan_version": "1.0",
                    "task_codes": ["TASK-001", "TASK-002"],
                }
            ]
        }
    )

    @field_validator("project_plan_id")
    @classmethod
    def validate_plan_id(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.strip()
            if not v:
                return None
        return v

    @field_validator("project_plan_version")
    @classmethod
    def validate_plan_version(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.strip()
            if not v:
                return None
        return v

    @field_validator("task_codes", mode="before")
    @classmethod
    def validate_task_codes(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return None
        if not isinstance(v, list):
            raise ValueError("Task codes must be a list.")
        cleaned = []
        for item in v:
            if not isinstance(item, str):
                raise ValueError("Task codes must be non-empty strings.")
            s = item.strip()
            if not s:
                raise ValueError(
                    "Task codes must not be empty or whitespace-only."
                )
            cleaned.append(s)
        return cleaned


# =====================================================================
# 8. Secret Detection (shared with ArtifactSpecification.configuration)
# =====================================================================

def _contains_secret(data: Any) -> bool:
    """Recursively detect secret-like keys in an arbitrary data structure."""
    if isinstance(data, dict):
        for key, value in data.items():
            key_normalized = str(key).strip().lower().replace("-", "_")
            if key_normalized in _SECRET_KEY_HINTS:
                return True
            if _contains_secret(value):
                return True
    elif isinstance(data, list):
        for item in data:
            if _contains_secret(item):
                return True
    return False


# =====================================================================
# 9. GenerationSpecification (Root Contract)
# =====================================================================

class GenerationSpecification(BaseModel):
    """
    Root contract describing what application artifacts should be generated.

    This is the structured, validated, deterministic, serializable contract
    between the future AI generation agent and the future scaffolding engine.

    The specification represents an INERT description of the intended
    application structure. It does NOT:
      - execute code
      - access the filesystem
      - make network calls
      - install packages
      - generate code

    Validation is deterministic: identical input always produces the
    same validation result. No timestamps, random IDs, or external
    state are used during validation.
    """
    schema_version: str = Field(
        default="1.0",
        description="Explicit specification schema version for safe evolution.",
    )
    application: ApplicationMetadata = Field(
        ...,
        description="Application metadata (name, description, code, version).",
    )
    modules: List[ModuleSpecification] = Field(
        default_factory=list,
        description="Logical application modules.",
    )
    artifacts: List[ArtifactSpecification] = Field(
        default_factory=list,
        description="Software artifacts/files to be generated.",
    )
    external_dependencies: Optional[List[ExternalPackageDependency]] = Field(
        None,
        description="External technology/package dependencies.",
    )
    traceability: Optional[TraceabilityReference] = Field(
        None,
        description="Specification-level traceability references.",
    )
    template_provenance: Optional[TemplateProvenance] = Field(
        None,
        description="Provenance: which ApplicationTemplate was used.",
    )
    technology_profile_provenance: Optional[TechnologyProfileProvenance] = Field(
        None,
        description="Provenance: which TechnologyProfile was used.",
    )
    project_plan_provenance: Optional[ProjectPlanProvenance] = Field(
        None,
        description="Provenance: which ProjectPlan motivated this specification.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "schema_version": "1.0",
                    "application": {
                        "name": "Incident Management System",
                        "description": "A web application for managing disaster incidents.",
                        "code": "incident-management",
                        "version": "1.0",
                    },
                    "modules": [
                        {
                            "code": "auth",
                            "name": "Authentication",
                            "description": "Login and access control.",
                        }
                    ],
                    "artifacts": [
                        {
                            "code": "auth_service",
                            "path": "backend/app/services/auth.py",
                            "artifact_type": "SOURCE",
                            "module_code": "auth",
                            "language": "python",
                        }
                    ],
                }
            ]
        }
    )

    # -- Schema version validation --

    @field_validator("schema_version")
    @classmethod
    def validate_schema_version(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise SchemaVersionError("Schema version must not be empty.")
        if v not in _SUPPORTED_SCHEMA_VERSIONS:
            raise SchemaVersionError(
                f"Unsupported schema version '{v}'. "
                f"Supported versions: {', '.join(sorted(_SUPPORTED_SCHEMA_VERSIONS))}."
            )
        return v

    # -- Top-level post-assignment validation --

    @model_validator(mode="after")
    def validate_specification_integrity(self) -> "GenerationSpecification":
        """Run deterministic cross-entity validation after field assignment."""
        errors: List[str] = []

        # --- Module uniqueness ---
        module_codes = [m.code for m in self.modules]
        seen_modules: set[str] = set()
        for code in module_codes:
            if code in seen_modules:
                errors.append(f"Duplicate module code: '{code}'.")
            seen_modules.add(code)

        # --- Artifact code uniqueness ---
        artifact_codes = [a.code for a in self.artifacts]
        seen_artifact_codes: set[str] = set()
        for code in artifact_codes:
            if code in seen_artifact_codes:
                errors.append(f"Duplicate artifact code: '{code}'.")
            seen_artifact_codes.add(code)

        # --- Artifact path uniqueness ---
        artifact_paths = [a.path for a in self.artifacts]
        seen_paths: set[str] = set()
        for path in artifact_paths:
            if path in seen_paths:
                errors.append(f"Duplicate artifact path: '{path}'.")
            seen_paths.add(path)

        # --- Artifact -> module references ---
        for artifact in self.artifacts:
            if artifact.module_code is not None:
                if artifact.module_code not in seen_modules:
                    errors.append(
                        f"Artifact '{artifact.code}' references nonexistent "
                        f"module '{artifact.module_code}'."
                    )

        # --- Artifact dependency validation ---
        all_artifact_codes = set(artifact_codes)
        all_dependency_sources: set[str] = set()
        all_dependency_targets: set[str] = set()

        for artifact in self.artifacts:
            if artifact.dependencies:
                for dep in artifact.dependencies:
                    source = dep.source_artifact_code
                    target = dep.target_artifact_code

                    if source not in all_artifact_codes:
                        errors.append(
                            f"Dependency source '{source}' does not match "
                            f"any artifact code in the specification."
                        )
                    if target not in all_artifact_codes:
                        errors.append(
                            f"Dependency target '{target}' does not match "
                            f"any artifact code in the specification."
                        )

                    if source == target:
                        errors.append(
                            f"Self-dependency detected: artifact '{source}'."
                        )

                    all_dependency_sources.add(source)
                    all_dependency_targets.add(target)

        # --- Cycle detection via topological sort ---
        adjacency: Dict[str, List[str]] = {
            code: [] for code in artifact_codes
        }
        for artifact in self.artifacts:
            if artifact.dependencies:
                for dep in artifact.dependencies:
                    src = dep.source_artifact_code
                    tgt = dep.target_artifact_code
                    if src in adjacency and tgt in adjacency:
                        adjacency[src].append(tgt)

        if _has_cycle(adjacency):
            errors.append(
                "Circular dependency detected among artifacts."
            )

        # --- Traceability reference validation ---
        _validate_traceability(self.traceability, errors, "specification-level")
        for module in self.modules:
            _validate_traceability(
                module.traceability, errors,
                f"module '{module.code}'"
            )
        for artifact in self.artifacts:
            _validate_traceability(
                artifact.traceability, errors,
                f"artifact '{artifact.code}'"
            )

        if errors:
            raise GenerationSpecificationError(
                "Generation specification validation failed:\n"
                + "\n".join(f"  - {e}" for e in errors)
            )

        return self


# =====================================================================
# 10. Internal Validation Helpers
# =====================================================================

def _has_cycle(adjacency: Dict[str, List[str]]) -> bool:
    """Detect cycles using iterative DFS (Kahn's algorithm)."""
    in_degree: Dict[str, int] = {node: 0 for node in adjacency}
    for node, neighbors in adjacency.items():
        for neighbor in neighbors:
            if neighbor in in_degree:
                in_degree[neighbor] += 1

    queue: List[str] = [node for node, degree in in_degree.items() if degree == 0]
    visited_count = 0

    while queue:
        current = queue.pop(0)
        visited_count += 1
        for neighbor in adjacency.get(current, []):
            if neighbor in in_degree:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

    return visited_count != len(in_degree)


def _validate_traceability(
    trace: Optional[TraceabilityReference],
    errors: List[str],
    context: str,
) -> None:
    """Validate a traceability reference for empty or non-string codes."""
    if trace is None:
        return

    fields = [
        ("requirement_codes", trace.requirement_codes),
        ("architecture_component_codes", trace.architecture_component_codes),
        ("architecture_api_codes", trace.architecture_api_codes),
        ("architecture_data_entity_codes", trace.architecture_data_entity_codes),
        ("task_codes", trace.task_codes),
    ]

    for field_name, codes in fields:
        if codes is None:
            continue
        for code in codes:
            if not isinstance(code, str) or not code.strip():
                errors.append(
                    f"Traceability {field_name} in {context} contains "
                    f"an empty or non-string code."
                )


def normalize_identifier(value: str) -> str:
    """
    Normalize an identifier to a canonical form.

    Replaces hyphens and whitespace with underscores, lowercases,
    and validates the strict identifier pattern.

    Args:
        value: The raw identifier string.

    Returns:
        Normalized identifier.

    Raises:
        IdentifierPatternError: If the value cannot be normalized to a
            valid identifier.
    """
    normalized = value.strip().lower().replace("-", "_")
    normalized = re.sub(r"\s+", "_", normalized)
    if not _STRICT_IDENTIFIER_RE.match(normalized):
        raise IdentifierPatternError(
            f"Cannot normalize '{value}' to a valid identifier. "
            f"Identifiers must match ^[a-z][a-z0-9_]*$."
        )
    return normalized


def validate_module_code(code: str) -> str:
    """Validate and normalize a module code. Returns the normalized code."""
    code = code.strip().lower()
    if not code:
        raise IdentifierPatternError("Module code must not be empty.")
    if not _MODULE_CODE_RE.match(code):
        raise IdentifierPatternError(
            f"Module code '{code}' must match ^[a-z][a-z0-9_-]*$."
        )
    return code


def validate_artifact_code(code: str) -> str:
    """Validate and normalize an artifact code. Returns the normalized code."""
    code = code.strip().lower()
    if not code:
        raise IdentifierPatternError("Artifact code must not be empty.")
    if not _STRICT_IDENTIFIER_RE.match(code):
        raise IdentifierPatternError(
            f"Artifact code '{code}' must match ^[a-z][a-z0-9_]*$."
        )
    return code
