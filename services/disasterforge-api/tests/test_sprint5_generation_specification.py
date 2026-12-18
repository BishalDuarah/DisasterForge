"""
Sprint 5.3A — Generation Specification Domain Contract Test Suite.

Tests the GenerationSpecification schema contract only. No AI, no database,
no filesystem, no REST endpoints.

Covers:
   1.  Valid minimal specification.
   2.  Missing required metadata.
   3.  Blank/whitespace fields in metadata.
   4.  Invalid identifiers.
   5.  Valid module with all fields.
   6.  Duplicate module code.
   7.  Invalid module code pattern.
   8.  Valid artifact.
   9.  Duplicate artifact code.
  10.  Duplicate artifact path.
  11.  Artifact referencing nonexistent module.
  12.  Unsafe absolute path.
  13.  Path traversal (..).
  14.  Null byte in path.
  15.  Valid artifact dependency.
  16.  Self dependency.
  17.  Circular dependency.
  18.  Nonexistent dependency target.
  19.  Valid traceability references.
  20.  Empty traceability codes rejected.
  21.  Multiple traceability categories.
  22.  Template provenance.
  23.  Technology profile provenance.
  24.  Project plan provenance.
  25.  Secret-looking metadata rejected.
  26.  Nested secret-looking configuration rejected.
  27.  JSON serialization.
  28.  JSON deserialization.
  29.  Round-trip serialization equivalence.
  30.  Deterministic validation.
  31.  Valid schema version.
  32.  Invalid schema version.
  33.  Full specification with all fields.
"""
import json
import pytest
from pydantic import ValidationError
from app.schemas.generation_specification import (
    ApplicationMetadata,
    ModuleSpecification,
    ArtifactSpecification,
    ArtifactDependency,
    TraceabilityReference,
    ExternalPackageDependency,
    TemplateProvenance,
    TechnologyProfileProvenance,
    ProjectPlanProvenance,
    GenerationSpecification,
    GenerationSpecificationError,
    normalize_identifier,
    validate_module_code,
    validate_artifact_code,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_spec(
    name="Test App",
    description="A test application.",
    code="test-app",
    version="1.0",
    modules=None,
    artifacts=None,
    external_dependencies=None,
    traceability=None,
    template_provenance=None,
    technology_profile_provenance=None,
    project_plan_provenance=None,
    schema_version="1.0",
):
    """Build a GenerationSpecification with reasonable defaults."""
    return GenerationSpecification(
        schema_version=schema_version,
        application=ApplicationMetadata(
            name=name,
            description=description,
            code=code,
            version=version,
        ),
        modules=modules or [],
        artifacts=artifacts or [],
        external_dependencies=external_dependencies,
        traceability=traceability,
        template_provenance=template_provenance,
        technology_profile_provenance=technology_profile_provenance,
        project_plan_provenance=project_plan_provenance,
    )


def _build_module(code="auth", name="Auth", description="Authentication.",
                  module_type="BACKEND", traceability=None):
    return ModuleSpecification(
        code=code, name=name, description=description,
        module_type=module_type, traceability=traceability,
    )


def _build_artifact(
    code="auth_service", path="backend/app/services/auth.py",
    artifact_type="SOURCE", module_code=None, description=None,
    language=None, purpose=None, traceability=None,
    configuration=None, dependencies=None,
):
    return ArtifactSpecification(
        code=code, path=path, artifact_type=artifact_type,
        module_code=module_code, description=description,
        language=language, purpose=purpose, traceability=traceability,
        configuration=configuration, dependencies=dependencies,
    )


def _build_traceability(
    requirement_codes=None, architecture_component_codes=None,
    architecture_api_codes=None, architecture_data_entity_codes=None,
    task_codes=None,
):
    return TraceabilityReference(
        requirement_codes=requirement_codes,
        architecture_component_codes=architecture_component_codes,
        architecture_api_codes=architecture_api_codes,
        architecture_data_entity_codes=architecture_data_entity_codes,
        task_codes=task_codes,
    )


# ===========================================================================
# 1. Basic Validation
# ===========================================================================

class TestBasicValidation:
    """Valid minimal specification, missing metadata, blank fields, invalid identifiers."""

    def test_valid_minimal_specification(self):
        """A specification with only application metadata is valid."""
        spec = _build_spec()
        assert spec.schema_version == "1.0"
        assert spec.application.name == "Test App"
        assert spec.modules == []
        assert spec.artifacts == []

    def test_valid_full_specification(self):
        """A specification with all fields populated is valid."""
        spec = _build_spec(
            modules=[_build_module()],
            artifacts=[_build_artifact(module_code="auth")],
            external_dependencies=[
                ExternalPackageDependency(name="fastapi", ecosystem="pypi")
            ],
            traceability=_build_traceability(requirement_codes=["REQ-001"]),
            template_provenance=TemplateProvenance(
                template_code="web-app", template_version="1.0"
            ),
            technology_profile_provenance=TechnologyProfileProvenance(
                technology_profile_code="react-fastapi",
                technology_profile_version="1.0",
            ),
            project_plan_provenance=ProjectPlanProvenance(
                project_plan_id="plan-001", project_plan_version="1.0"
            ),
        )
        assert spec.application.code == "test-app"
        assert len(spec.modules) == 1
        assert len(spec.artifacts) == 1
        assert len(spec.external_dependencies) == 1

    def test_missing_application_metadata_rejected(self):
        """A specification without application metadata is rejected."""
        with pytest.raises(ValidationError):
            GenerationSpecification(
                schema_version="1.0",
                modules=[],
                artifacts=[],
            )

    def test_blank_application_name_rejected(self):
        """A whitespace-only application name is rejected."""
        with pytest.raises(ValidationError):
            ApplicationMetadata(
                name="   ",
                description="Valid.",
                code="valid-code",
                version="1.0",
            )

    def test_blank_application_code_rejected(self):
        """An empty application code is rejected."""
        with pytest.raises(ValidationError):
            ApplicationMetadata(
                name="Valid",
                description="Valid.",
                code="",
                version="1.0",
            )

    def test_blank_application_description_rejected(self):
        """An empty application description is rejected."""
        with pytest.raises(ValidationError):
            ApplicationMetadata(
                name="Valid",
                description="",
                code="valid-code",
                version="1.0",
            )

    def test_invalid_application_code_pattern_rejected(self):
        """Application code with uppercase or special characters is rejected."""
        with pytest.raises(ValidationError):
            ApplicationMetadata(
                name="Valid",
                description="Valid.",
                code="Invalid Code!",
                version="1.0",
            )

    def test_invalid_module_code_pattern_rejected(self):
        """Module code with uppercase or spaces is rejected."""
        with pytest.raises(ValidationError):
            ModuleSpecification(
                code="Invalid Code",
                name="Valid",
            )

    def test_invalid_artifact_code_pattern_rejected(self):
        """Artifact code with hyphens is rejected (strict pattern)."""
        with pytest.raises(ValidationError):
            ArtifactSpecification(
                code="invalid-code",
                path="valid/path.py",
                artifact_type="SOURCE",
            )


# ===========================================================================
# 2. Modules
# ===========================================================================

class TestModules:
    """Valid module, duplicate code, invalid reference."""

    def test_valid_module(self):
        """A valid module with all fields is accepted."""
        m = _build_module()
        assert m.code == "auth"
        assert m.name == "Auth"
        assert m.module_type == "BACKEND"

    def test_module_code_normalized_to_lowercase(self):
        """Module code is normalized to lowercase."""
        m = ModuleSpecification(code="AUTH", name="Auth")
        assert m.code == "auth"

    def test_module_code_allows_hyphens(self):
        """Module code allows hyphens."""
        m = ModuleSpecification(code="my-module", name="My Module")
        assert m.code == "my-module"

    def test_duplicate_module_code_rejected(self):
        """Two modules with the same code are rejected."""
        with pytest.raises(ValidationError, match="Duplicate module code"):
            _build_spec(
                modules=[
                    ModuleSpecification(code="auth", name="Auth 1"),
                    ModuleSpecification(code="auth", name="Auth 2"),
                ]
            )

    def test_different_module_codes_allowed(self):
        """Modules with different codes are accepted."""
        spec = _build_spec(
            modules=[
                ModuleSpecification(code="auth", name="Auth"),
                ModuleSpecification(code="dashboard", name="Dashboard"),
            ]
        )
        assert len(spec.modules) == 2

    def test_module_code_whitespace_stripped(self):
        """Module code has leading/trailing whitespace stripped."""
        m = ModuleSpecification(code="  auth  ", name="Auth")
        assert m.code == "auth"


# ===========================================================================
# 3. Artifacts
# ===========================================================================

class TestArtifacts:
    """Valid artifact, duplicate code, duplicate path, nonexistent module."""

    def test_valid_artifact(self):
        """A valid artifact with all fields is accepted."""
        a = _build_artifact()
        assert a.code == "auth_service"
        assert a.path == "backend/app/services/auth.py"
        assert a.artifact_type == "SOURCE"

    def test_duplicate_artifact_code_rejected(self):
        """Two artifacts with the same code are rejected."""
        with pytest.raises(ValidationError, match="Duplicate artifact code"):
            _build_spec(
                artifacts=[
                    ArtifactSpecification(
                        code="auth", path="a.py", artifact_type="SOURCE"
                    ),
                    ArtifactSpecification(
                        code="auth", path="b.py", artifact_type="SOURCE"
                    ),
                ]
            )

    def test_duplicate_artifact_path_rejected(self):
        """Two artifacts with the same path are rejected."""
        with pytest.raises(ValidationError, match="Duplicate artifact path"):
            _build_spec(
                artifacts=[
                    ArtifactSpecification(
                        code="auth_a", path="auth.py", artifact_type="SOURCE"
                    ),
                    ArtifactSpecification(
                        code="auth_b", path="auth.py", artifact_type="SOURCE"
                    ),
                ]
            )

    def test_artifact_referencing_nonexistent_module_rejected(self):
        """An artifact referencing a nonexistent module code is rejected."""
        with pytest.raises(ValidationError, match="nonexistent module"):
            _build_spec(
                modules=[ModuleSpecification(code="auth", name="Auth")],
                artifacts=[
                    ArtifactSpecification(
                        code="dashboard_service",
                        path="dashboard/service.py",
                        artifact_type="SOURCE",
                        module_code="dashboard",
                    )
                ],
            )

    def test_artifact_without_module_accepted(self):
        """An artifact with no module_code is accepted."""
        spec = _build_spec(
            artifacts=[
                ArtifactSpecification(
                    code="readme", path="README.md",
                    artifact_type="DOCUMENTATION",
                )
            ]
        )
        assert spec.artifacts[0].module_code is None

    def test_artifact_with_valid_module_reference_accepted(self):
        """An artifact referencing an existing module code is accepted."""
        spec = _build_spec(
            modules=[ModuleSpecification(code="auth", name="Auth")],
            artifacts=[
                ArtifactSpecification(
                    code="auth_service",
                    path="auth/service.py",
                    artifact_type="SOURCE",
                    module_code="auth",
                )
            ],
        )
        assert spec.artifacts[0].module_code == "auth"

    def test_artifact_code_normalized_to_lowercase(self):
        """Artifact code is normalized to lowercase."""
        a = ArtifactSpecification(
            code="AUTH_SERVICE", path="auth/service.py",
            artifact_type="SOURCE",
        )
        assert a.code == "auth_service"


# ===========================================================================
# 4. Path Safety
# ===========================================================================

class TestPathSafety:
    """Absolute path, .. traversal, null byte, Windows path."""

    def test_absolute_path_rejected(self):
        """An absolute path starting with / is rejected."""
        with pytest.raises(ValidationError, match="relative path"):
            ArtifactSpecification(
                code="bad", path="/etc/passwd", artifact_type="SOURCE"
            )

    def test_path_traversal_rejected(self):
        """A path containing .. is rejected."""
        with pytest.raises(ValidationError, match="segments"):
            ArtifactSpecification(
                code="bad", path="../secret.py", artifact_type="SOURCE"
            )

    def test_null_byte_rejected(self):
        """A path containing a null byte is rejected."""
        with pytest.raises(ValidationError, match="null bytes"):
            ArtifactSpecification(
                code="bad", path="bad\x00.py", artifact_type="SOURCE"
            )

    def test_windows_absolute_path_rejected(self):
        """A Windows absolute path is rejected."""
        with pytest.raises(ValidationError, match="Windows path"):
            ArtifactSpecification(
                code="bad", path="C:\\Windows\\file.py", artifact_type="SOURCE"
            )

    def test_unc_path_rejected(self):
        """A UNC path starting with // is rejected."""
        with pytest.raises(ValidationError, match="relative path"):
            ArtifactSpecification(
                code="bad", path="//server/share/file.py",
                artifact_type="SOURCE",
            )

    def test_dot_segment_rejected(self):
        """A path with a bare . segment is rejected."""
        with pytest.raises(ValidationError, match="segments"):
            ArtifactSpecification(
                code="bad", path="./file.py", artifact_type="SOURCE"
            )

    def test_empty_path_rejected(self):
        """An empty path is rejected."""
        with pytest.raises(ValidationError):
            ArtifactSpecification(
                code="bad", path="", artifact_type="SOURCE"
            )

    def test_valid_relative_paths_accepted(self):
        """Various valid relative paths are accepted."""
        valid_paths = [
            "README.md",
            "backend/app/main.py",
            "frontend/src/pages/Dashboard.tsx",
            "docs/architecture.md",
            "tests/test_main.py",
            "config/settings.json",
        ]
        for i, path in enumerate(valid_paths):
            a = ArtifactSpecification(
                code=f"artifact_{i}",
                path=path,
                artifact_type="SOURCE",
            )
            assert a.path == path


# ===========================================================================
# 5. Artifact Type
# ===========================================================================

class TestArtifactType:
    """Valid artifact types, invalid artifact types."""

    def test_valid_artifact_types_accepted(self):
        """All defined artifact types are accepted."""
        for atype in [
            "SOURCE", "CONFIGURATION", "DATABASE", "API", "TEST",
            "DOCUMENTATION",
        ]:
            a = ArtifactSpecification(
                code=f"test_{atype.lower()}", path="test.py",
                artifact_type=atype,
            )
            assert a.artifact_type == atype

    def test_artifact_type_normalized_to_uppercase(self):
        """Artifact type is normalized to uppercase."""
        a = ArtifactSpecification(
            code="test", path="test.py", artifact_type="source"
        )
        assert a.artifact_type == "SOURCE"

    def test_invalid_artifact_type_rejected(self):
        """An unknown artifact type is rejected."""
        with pytest.raises(ValidationError, match="Artifact type"):
            ArtifactSpecification(
                code="test", path="test.py", artifact_type="INVALID"
            )


# ===========================================================================
# 6. Dependencies
# ===========================================================================

class TestDependencies:
    """Valid dependency, self dependency, circular dependency, nonexistent target."""

    def test_valid_dependency(self):
        """A valid artifact dependency is accepted."""
        dep = ArtifactDependency(
            source_artifact_code="service",
            target_artifact_code="model",
            dependency_type="IMPORT",
        )
        assert dep.source_artifact_code == "service"
        assert dep.target_artifact_code == "model"

    def test_self_dependency_rejected(self):
        """An artifact depending on itself is rejected."""
        with pytest.raises(ValidationError, match="Self-dependency"):
            _build_spec(
                artifacts=[
                    ArtifactSpecification(
                        code="service",
                        path="service.py",
                        artifact_type="SOURCE",
                        dependencies=[
                            ArtifactDependency(
                                source_artifact_code="service",
                                target_artifact_code="service",
                            )
                        ],
                    )
                ],
            )

    def test_circular_dependency_rejected(self):
        """A cycle among artifacts is rejected."""
        with pytest.raises(ValidationError, match="Circular dependency"):
            _build_spec(
                artifacts=[
                    ArtifactSpecification(
                        code="a",
                        path="a.py",
                        artifact_type="SOURCE",
                        dependencies=[
                            ArtifactDependency(
                                source_artifact_code="a",
                                target_artifact_code="b",
                            )
                        ],
                    ),
                    ArtifactSpecification(
                        code="b",
                        path="b.py",
                        artifact_type="SOURCE",
                        dependencies=[
                            ArtifactDependency(
                                source_artifact_code="b",
                                target_artifact_code="a",
                            )
                        ],
                    ),
                ],
            )

    def test_longer_circular_dependency_rejected(self):
        """A longer cycle (A->B->C->A) is rejected."""
        with pytest.raises(ValidationError, match="Circular dependency"):
            _build_spec(
                artifacts=[
                    ArtifactSpecification(
                        code="a",
                        path="a.py",
                        artifact_type="SOURCE",
                        dependencies=[
                            ArtifactDependency(
                                source_artifact_code="a",
                                target_artifact_code="b",
                            )
                        ],
                    ),
                    ArtifactSpecification(
                        code="b",
                        path="b.py",
                        artifact_type="SOURCE",
                        dependencies=[
                            ArtifactDependency(
                                source_artifact_code="b",
                                target_artifact_code="c",
                            )
                        ],
                    ),
                    ArtifactSpecification(
                        code="c",
                        path="c.py",
                        artifact_type="SOURCE",
                        dependencies=[
                            ArtifactDependency(
                                source_artifact_code="c",
                                target_artifact_code="a",
                            )
                        ],
                    ),
                ],
            )

    def test_nonexistent_dependency_target_rejected(self):
        """A dependency targeting a nonexistent artifact code is rejected."""
        with pytest.raises(ValidationError, match="does not match"):
            _build_spec(
                artifacts=[
                    ArtifactSpecification(
                        code="service",
                        path="service.py",
                        artifact_type="SOURCE",
                        dependencies=[
                            ArtifactDependency(
                                source_artifact_code="service",
                                target_artifact_code="nonexistent",
                            )
                        ],
                    )
                ],
            )

    def test_nonexistent_dependency_source_rejected(self):
        """A dependency with a nonexistent source artifact code is rejected."""
        with pytest.raises(ValidationError, match="does not match"):
            _build_spec(
                artifacts=[
                    ArtifactSpecification(
                        code="model",
                        path="model.py",
                        artifact_type="SOURCE",
                    ),
                    ArtifactSpecification(
                        code="service",
                        path="service.py",
                        artifact_type="SOURCE",
                        dependencies=[
                            ArtifactDependency(
                                source_artifact_code="nonexistent",
                                target_artifact_code="model",
                            )
                        ],
                    ),
                ],
            )

    def test_linear_dependency_chain_accepted(self):
        """A non-cyclic dependency chain (A->B->C) is accepted."""
        spec = _build_spec(
            artifacts=[
                ArtifactSpecification(
                    code="service",
                    path="service.py",
                    artifact_type="SOURCE",
                    dependencies=[
                        ArtifactDependency(
                            source_artifact_code="service",
                            target_artifact_code="model",
                        )
                    ],
                ),
                ArtifactSpecification(
                    code="model",
                    path="model.py",
                    artifact_type="SOURCE",
                    dependencies=[
                        ArtifactDependency(
                            source_artifact_code="model",
                            target_artifact_code="schema",
                        )
                    ],
                ),
                ArtifactSpecification(
                    code="schema",
                    path="schema.py",
                    artifact_type="SOURCE",
                ),
            ],
        )
        assert len(spec.artifacts) == 3

    def test_dependency_codes_normalized_to_lowercase(self):
        """Dependency artifact codes are normalized to lowercase."""
        dep = ArtifactDependency(
            source_artifact_code="SERVICE",
            target_artifact_code="MODEL",
        )
        assert dep.source_artifact_code == "service"
        assert dep.target_artifact_code == "model"


# ===========================================================================
# 7. Traceability
# ===========================================================================

class TestTraceability:
    """Valid requirement/task/architecture references, malformed references."""

    def test_valid_traceability_references(self):
        """A traceability reference with all categories is accepted."""
        trace = _build_traceability(
            requirement_codes=["REQ-001", "REQ-002"],
            architecture_component_codes=["AUTH-SERVICE"],
            architecture_api_codes=["API-LOGIN"],
            architecture_data_entity_codes=["ENTITY-USER"],
            task_codes=["TASK-001", "TASK-002"],
        )
        assert trace.requirement_codes == ["REQ-001", "REQ-002"]
        assert trace.architecture_component_codes == ["AUTH-SERVICE"]
        assert trace.architecture_api_codes == ["API-LOGIN"]
        assert trace.architecture_data_entity_codes == ["ENTITY-USER"]
        assert trace.task_codes == ["TASK-001", "TASK-002"]

    def test_empty_traceability_codes_rejected(self):
        """An empty string in a traceability code list is rejected."""
        with pytest.raises(ValidationError):
            TraceabilityReference(
                requirement_codes=["REQ-001", ""],
            )

    def test_whitespace_only_traceability_code_rejected(self):
        """A whitespace-only traceability code is rejected."""
        with pytest.raises(ValidationError):
            TraceabilityReference(
                task_codes=["  "],
            )

    def test_traceability_on_modules_accepted(self):
        """Traceability references on modules are accepted."""
        trace = _build_traceability(requirement_codes=["REQ-001"])
        m = ModuleSpecification(
            code="auth", name="Auth", traceability=trace
        )
        assert m.traceability is not None
        assert m.traceability.requirement_codes == ["REQ-001"]

    def test_traceability_on_artifacts_accepted(self):
        """Traceability references on artifacts are accepted."""
        trace = _build_traceability(task_codes=["TASK-001"])
        a = ArtifactSpecification(
            code="auth_service",
            path="auth/service.py",
            artifact_type="SOURCE",
            traceability=trace,
        )
        assert a.traceability is not None
        assert a.traceability.task_codes == ["TASK-001"]

    def test_specification_level_traceability_accepted(self):
        """Specification-level traceability is accepted."""
        spec = _build_spec(
            traceability=_build_traceability(
                requirement_codes=["REQ-001"],
                task_codes=["TASK-001"],
            )
        )
        assert spec.traceability is not None
        assert spec.traceability.requirement_codes == ["REQ-001"]
        assert spec.traceability.task_codes == ["TASK-001"]

    def test_none_traceability_fields_accepted(self):
        """None values for traceability code lists are accepted."""
        trace = TraceabilityReference()
        assert trace.requirement_codes is None
        assert trace.task_codes is None


# ===========================================================================
# 8. Provenance
# ===========================================================================

class TestProvenance:
    """Template provenance, technology profile provenance, project plan provenance."""

    def test_template_provenance(self):
        """Template provenance with code and version is accepted."""
        tp = TemplateProvenance(
            template_code="web-app",
            template_version="1.0",
        )
        assert tp.template_code == "web-app"
        assert tp.template_version == "1.0"

    def test_template_provenance_code_normalized(self):
        """Template code is normalized to lowercase."""
        tp = TemplateProvenance(
            template_code="WEB-APP",
            template_version="1.0",
        )
        assert tp.template_code == "web-app"

    def test_technology_profile_provenance(self):
        """Technology profile provenance is accepted."""
        pp = TechnologyProfileProvenance(
            technology_profile_code="react-fastapi",
            technology_profile_version="1.0",
        )
        assert pp.technology_profile_code == "react-fastapi"
        assert pp.technology_profile_version == "1.0"

    def test_project_plan_provenance(self):
        """Project plan provenance with task codes is accepted."""
        pp = ProjectPlanProvenance(
            project_plan_id="plan-001",
            project_plan_version="2.0",
            task_codes=["TASK-001", "TASK-002"],
        )
        assert pp.project_plan_id == "plan-001"
        assert pp.project_plan_version == "2.0"
        assert pp.task_codes == ["TASK-001", "TASK-002"]

    def test_project_plan_provenance_all_none(self):
        """Project plan provenance with all None fields is accepted."""
        pp = ProjectPlanProvenance()
        assert pp.project_plan_id is None
        assert pp.project_plan_version is None
        assert pp.task_codes is None

    def test_project_plan_task_codes_whitespace_stripped(self):
        """Project plan task codes have whitespace stripped."""
        pp = ProjectPlanProvenance(
            task_codes=["  TASK-001  ", "TASK-002"],
        )
        assert pp.task_codes == ["TASK-001", "TASK-002"]

    def test_specification_with_all_provenance(self):
        """A specification with all provenance fields is accepted."""
        spec = _build_spec(
            template_provenance=TemplateProvenance(
                template_code="web-app", template_version="1.0"
            ),
            technology_profile_provenance=TechnologyProfileProvenance(
                technology_profile_code="react-fastapi",
                technology_profile_version="1.0",
            ),
            project_plan_provenance=ProjectPlanProvenance(
                project_plan_id="plan-001", project_plan_version="1.0"
            ),
        )
        assert spec.template_provenance.template_code == "web-app"
        assert (spec.technology_profile_provenance
                .technology_profile_code == "react-fastapi")
        assert spec.project_plan_provenance.project_plan_id == "plan-001"


# ===========================================================================
# 9. Secret Safety
# ===========================================================================

class TestSecretSafety:
    """Secret-looking metadata rejected, nested secret-looking config rejected."""

    def test_secret_in_configuration_rejected(self):
        """Artifact configuration containing a secret key is rejected."""
        with pytest.raises(ValidationError, match="secrets"):
            ArtifactSpecification(
                code="config_file",
                path="config.py",
                artifact_type="CONFIGURATION",
                configuration={"api_key": "sk-12345"},
            )

    def test_nested_secret_in_configuration_rejected(self):
        """Artifact configuration with a deeply nested secret is rejected."""
        with pytest.raises(ValidationError, match="secrets"):
            ArtifactSpecification(
                code="config_file",
                path="config.py",
                artifact_type="CONFIGURATION",
                configuration={
                    "database": {
                        "credentials": {
                            "password": "hunter2"
                        }
                    }
                },
            )

    def test_secret_key_in_configuration_rejected(self):
        """Secret key variations are detected."""
        secret_keys = [
            "api_key", "apikey", "api_secret", "secret", "password",
            "token", "access_token", "refresh_token", "auth_token",
            "credential", "credentials", "private_key", "secret_key",
        ]
        for key in secret_keys:
            with pytest.raises(ValidationError, match="secrets"):
                ArtifactSpecification(
                    code="config",
                    path="config.py",
                    artifact_type="CONFIGURATION",
                    configuration={key: "value"},
                )

    def test_non_secret_configuration_accepted(self):
        """Configuration without secret keys is accepted."""
        a = ArtifactSpecification(
            code="config",
            path="config.py",
            artifact_type="CONFIGURATION",
            configuration={
                "database": {"engine": "postgresql", "host": "localhost"},
                "api": {"style": "rest"},
            },
        )
        assert a.configuration["database"]["engine"] == "postgresql"

    def test_none_configuration_accepted(self):
        """None configuration is accepted."""
        a = ArtifactSpecification(
            code="config",
            path="config.py",
            artifact_type="CONFIGURATION",
            configuration=None,
        )
        assert a.configuration is None


# ===========================================================================
# 10. Serialization
# ===========================================================================

class TestSerialization:
    """JSON serialization, deserialization, round-trip equivalence."""

    def test_json_serialization(self):
        """A specification can be serialized to a JSON-compatible dict."""
        spec = _build_spec(
            modules=[_build_module()],
            artifacts=[_build_artifact(module_code="auth")],
            traceability=_build_traceability(requirement_codes=["REQ-001"]),
            template_provenance=TemplateProvenance(
                template_code="web-app", template_version="1.0"
            ),
        )
        dumped = spec.model_dump(mode="json")
        assert isinstance(dumped, dict)
        assert dumped["schema_version"] == "1.0"
        assert dumped["application"]["code"] == "test-app"
        assert dumped["modules"][0]["code"] == "auth"
        assert dumped["artifacts"][0]["code"] == "auth_service"
        assert dumped["traceability"]["requirement_codes"] == ["REQ-001"]
        assert dumped["template_provenance"]["template_code"] == "web-app"

    def test_json_string_serialization(self):
        """A specification can be serialized to a JSON string."""
        spec = _build_spec()
        json_str = spec.model_dump_json()
        assert isinstance(json_str, str)
        parsed = json.loads(json_str)
        assert parsed["schema_version"] == "1.0"

    def test_json_deserialization(self):
        """A specification can be deserialized from a JSON dict."""
        data = {
            "schema_version": "1.0",
            "application": {
                "name": "Test App",
                "description": "A test.",
                "code": "test-app",
                "version": "1.0",
            },
            "modules": [
                {"code": "auth", "name": "Auth"}
            ],
            "artifacts": [
                {
                    "code": "auth_service",
                    "path": "auth/service.py",
                    "artifact_type": "SOURCE",
                }
            ],
        }
        spec = GenerationSpecification.model_validate(data)
        assert spec.application.code == "test-app"
        assert len(spec.modules) == 1
        assert spec.modules[0].code == "auth"
        assert len(spec.artifacts) == 1

    def test_json_string_deserialization(self):
        """A specification can be deserialized from a JSON string."""
        spec = _build_spec(
            modules=[_build_module()],
            artifacts=[_build_artifact(module_code="auth")],
        )
        json_str = spec.model_dump_json()
        restored = GenerationSpecification.model_validate_json(json_str)
        assert restored.application.code == spec.application.code
        assert len(restored.modules) == len(spec.modules)
        assert len(restored.artifacts) == len(spec.artifacts)

    def test_round_trip_equivalence(self):
        """Serialize -> deserialize produces an equivalent object."""
        original = _build_spec(
            modules=[_build_module()],
            artifacts=[_build_artifact(module_code="auth")],
            external_dependencies=[
                ExternalPackageDependency(name="fastapi", ecosystem="pypi")
            ],
            traceability=_build_traceability(requirement_codes=["REQ-001"]),
            template_provenance=TemplateProvenance(
                template_code="web-app", template_version="1.0"
            ),
            technology_profile_provenance=TechnologyProfileProvenance(
                technology_profile_code="react-fastapi",
                technology_profile_version="1.0",
            ),
            project_plan_provenance=ProjectPlanProvenance(
                project_plan_id="plan-001",
                project_plan_version="1.0",
                task_codes=["TASK-001"],
            ),
        )
        dumped = original.model_dump(mode="json")
        restored = GenerationSpecification.model_validate(dumped)

        assert restored.schema_version == original.schema_version
        assert restored.application.name == original.application.name
        assert restored.application.code == original.application.code
        assert len(restored.modules) == len(original.modules)
        assert len(restored.artifacts) == len(original.artifacts)
        assert restored.modules[0].code == original.modules[0].code
        assert restored.artifacts[0].code == original.artifacts[0].code
        assert restored.artifacts[0].path == original.artifacts[0].path
        assert (restored.traceability.requirement_codes
                == original.traceability.requirement_codes)
        assert (restored.template_provenance.template_code
                == original.template_provenance.template_code)

    def test_serialization_contains_no_python_objects(self):
        """The serialized representation contains only JSON-safe types."""
        spec = _build_spec(
            modules=[_build_module()],
            artifacts=[_build_artifact(module_code="auth")],
        )
        dumped = spec.model_dump(mode="json")
        json_str = json.dumps(dumped)
        assert isinstance(json_str, str)
        reparsed = json.loads(json_str)
        assert reparsed["application"]["code"] == "test-app"


# ===========================================================================
# 11. Determinism
# ===========================================================================

class TestDeterminism:
    """Same input produces equivalent validation/result."""

    def test_deterministic_validation_success(self):
        """Two specs built from the same input both pass validation."""
        kwargs = dict(
            modules=[_build_module()],
            artifacts=[_build_artifact(module_code="auth")],
        )
        spec_a = _build_spec(**kwargs)
        spec_b = _build_spec(**kwargs)
        assert spec_a.application.code == spec_b.application.code
        assert spec_a.modules[0].code == spec_b.modules[0].code

    def test_deterministic_validation_failure(self):
        """Two specs built from the same invalid input both fail."""
        kwargs = dict(
            modules=[
                ModuleSpecification(code="auth", name="Auth 1"),
                ModuleSpecification(code="auth", name="Auth 2"),
            ],
        )
        with pytest.raises(ValidationError):
            _build_spec(**kwargs)
        with pytest.raises(ValidationError):
            _build_spec(**kwargs)

    def test_no_timestamps_in_validation(self):
        """Validation does not introduce timestamps or random values."""
        spec = _build_spec()
        dumped = spec.model_dump(mode="json")
        json_str = json.dumps(dumped)
        assert "created_at" not in json_str
        assert "updated_at" not in json_str


# ===========================================================================
# 12. Schema Version
# ===========================================================================

class TestSchemaVersion:
    """Valid schema version, invalid/unsupported version."""

    def test_valid_schema_version(self):
        """Schema version 1.0 is accepted."""
        spec = _build_spec(schema_version="1.0")
        assert spec.schema_version == "1.0"

    def test_invalid_schema_version_rejected(self):
        """An unsupported schema version is rejected."""
        with pytest.raises(ValidationError, match="Unsupported schema version"):
            _build_spec(schema_version="2.0")

    def test_empty_schema_version_rejected(self):
        """An empty schema version is rejected."""
        with pytest.raises(ValidationError, match="Schema version"):
            _build_spec(schema_version="")

    def test_schema_version_whitespace_stripped(self):
        """Schema version has whitespace stripped."""
        spec = _build_spec(schema_version="  1.0  ")
        assert spec.schema_version == "1.0"


# ===========================================================================
# 13. Utility Functions
# ===========================================================================

class TestUtilityFunctions:
    """normalize_identifier, validate_module_code, validate_artifact_code."""

    def test_normalize_identifier_hyphens_to_underscores(self):
        """Hyphens in identifiers are replaced with underscores."""
        assert normalize_identifier("my-module") == "my_module"

    def test_normalize_identifier_lowercases(self):
        """Identifiers are lowercased."""
        assert normalize_identifier("MyModule") == "mymodule"

    def test_normalize_identifier_rejects_invalid(self):
        """Identifiers that cannot be normalized are rejected."""
        with pytest.raises(Exception):
            normalize_identifier("123starts_with_number")

    def test_validate_module_code_valid(self):
        """Valid module codes pass validation."""
        assert validate_module_code("auth") == "auth"
        assert validate_module_code("my-module") == "my-module"

    def test_validate_module_code_empty_rejected(self):
        """Empty module codes are rejected."""
        with pytest.raises(Exception):
            validate_module_code("")

    def test_validate_artifact_code_valid(self):
        """Valid artifact codes pass validation."""
        assert validate_artifact_code("auth_service") == "auth_service"

    def test_validate_artifact_code_hyphen_rejected(self):
        """Artifact codes with hyphens are rejected (strict pattern)."""
        with pytest.raises(Exception):
            validate_artifact_code("auth-service")


# ===========================================================================
# 14. External Dependencies
# ===========================================================================

class TestExternalDependencies:
    """External package dependencies."""

    def test_valid_external_dependency(self):
        """A valid external package dependency is accepted."""
        dep = ExternalPackageDependency(
            name="fastapi",
            version_constraint=">=0.100.0",
            ecosystem="pypi",
            description="Web framework.",
        )
        assert dep.name == "fastapi"
        assert dep.version_constraint == ">=0.100.0"

    def test_external_dependency_name_stripped(self):
        """Package name has whitespace stripped."""
        dep = ExternalPackageDependency(name="  fastapi  ")
        assert dep.name == "fastapi"

    def test_empty_external_dependency_name_rejected(self):
        """An empty package name is rejected."""
        with pytest.raises(ValidationError):
            ExternalPackageDependency(name="")

    def test_specification_with_external_dependencies(self):
        """A specification with external dependencies is accepted."""
        spec = _build_spec(
            external_dependencies=[
                ExternalPackageDependency(name="fastapi", ecosystem="pypi"),
                ExternalPackageDependency(name="sqlalchemy", ecosystem="pypi"),
            ]
        )
        assert len(spec.external_dependencies) == 2
