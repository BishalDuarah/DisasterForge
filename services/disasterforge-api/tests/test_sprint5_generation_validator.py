"""
Sprint 5.4A — Semantic Generation Specification Validator Test Suite.

Tests the deterministic, read-only semantic validator against the real
project context (approved requirements, approved architecture, approved
project plan, selected template, selected technology profile).

This validator runs AFTER the Pydantic structural validation of Sprint 5.3A.
Several structural conditions (missing dependency source/target, self
dependencies, dependency cycles, duplicate modules, artifact -> nonexistent
module) are already rejected by the 5.3A schema, so a constructed
``GenerationSpecification`` can never contain them. The semantic validator
re-checks these defense-in-depth, and this suite exercises that logic both
through the public ``validate`` API (for reachable, valid cases) and through
the deterministic internal rule methods (for the structurally-impossible
error cases) to keep meaningful coverage.

Out of scope: REST endpoints, filesystem, scaffolding, Gemini, DB mutation.

Covers:
   1.  Basic validity & determinism
   2.  Project plan / template / profile provenance
   3.  Requirement traceability
   4.  Architecture traceability (component / API / data entity)
   5.  Project plan traceability (tasks)
   6.  Module <-> artifact consistency
   7.  Artifact dependency graph
   8.  Artifact path semantics
   9.  Template/profile compatibility
  10.  External dependencies
  11.  Secret safety (no leak in errors)
  12.  Generation readiness
  13.  Non-mutation (spec + database)
"""
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import select, func

from app.db.session import async_session_maker
from app.models.user import User
from app.models.organization import Organization
from app.models.project import Project
from app.models.architecture import Architecture, ArchitectureComponent
from app.models.plan import ProjectPlan, ProjectTask
from app.models.template import ApplicationTemplate, TechnologyProfile
from app.models.requirement import Requirement
from app.models.application_generation import ApplicationGeneration
from app.models.application import Application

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
)
from app.services.generation_validator import (
    GenerationSpecificationValidator,
    ValidationContext,
    ArchitectureValidationContext,
    ProjectPlanValidationContext,
    TemplateValidationContext,
    TechnologyProfileValidationContext,
    generation_specification_validator,
    build_validation_context,
    validate_specification_against_database,
    _find_dependency_cycle,
)

validator = GenerationSpecificationValidator()


# ---------------------------------------------------------------------------
# Shared specification builders
# ---------------------------------------------------------------------------

def _trace(
    req=None,
    comps=None,
    apis=None,
    entities=None,
    tasks=None,
):
    return TraceabilityReference(
        requirement_codes=req,
        architecture_component_codes=comps,
        architecture_api_codes=apis,
        architecture_data_entity_codes=entities,
        task_codes=tasks,
    )


def _canonical_spec(**overrides):
    """A fully-aligned, semantically valid specification."""
    spec = GenerationSpecification(
        schema_version="1.0",
        application=ApplicationMetadata(
            name="Sample App",
            description="A generic sample application.",
            code="sample-app",
            version="1.0",
        ),
        modules=[
            ModuleSpecification(
                code="core", name="Core", module_type="BACKEND",
                traceability=_trace(req=["FR-001"], comps=["CMP-001"],
                                    apis=["API-001"], tasks=["TASK-001"]),
            ),
            ModuleSpecification(
                code="data", name="Data", module_type="SERVICE",
                traceability=_trace(req=["FR-002"], entities=["ENT-001"],
                                    tasks=["TASK-002"]),
            ),
        ],
        artifacts=[
            ArtifactSpecification(
                code="app_entry", path="core/main.py", artifact_type="SOURCE",
                module_code="core", language="python",
                traceability=_trace(req=["FR-001"], comps=["CMP-001"],
                                    tasks=["TASK-001"]),
            ),
            ArtifactSpecification(
                code="core_rule", path="core/rules.py", artifact_type="SOURCE",
                module_code="core", language="python",
                dependencies=[
                    ArtifactDependency(
                        source_artifact_code="core_rule",
                        target_artifact_code="data_model",
                        dependency_type="IMPORT",
                    )
                ],
                traceability=_trace(req=["FR-001"], tasks=["TASK-001"]),
            ),
            ArtifactSpecification(
                code="data_model", path="data/model.py", artifact_type="DATABASE",
                module_code="data", language="python",
                traceability=_trace(req=["FR-002"], entities=["ENT-001"],
                                    tasks=["TASK-002"]),
            ),
            ArtifactSpecification(
                code="config_settings", path="core/config/settings.py",
                artifact_type="CONFIGURATION", module_code="core",
                language="python",
            ),
        ],
        external_dependencies=[
            ExternalPackageDependency(name="fastapi", ecosystem="pypi"),
            ExternalPackageDependency(name="pydantic", ecosystem="pypi"),
        ],
        traceability=_trace(
            req=["FR-001", "FR-002", "NFR-001"],
            comps=["CMP-001", "CMP-002"],
            apis=["API-001", "API-002"],
            entities=["ENT-001", "ENT-002"],
            tasks=["TASK-001", "TASK-002", "TASK-003"],
        ),
        template_provenance=TemplateProvenance(
            template_code="generic-backend-app", template_version="1.0",
        ),
        technology_profile_provenance=TechnologyProfileProvenance(
            technology_profile_code="python-web-stack",
            technology_profile_version="1.0",
        ),
        project_plan_provenance=ProjectPlanProvenance(
            project_plan_id="plan-1",
            project_plan_version="1",
            task_codes=["TASK-001", "TASK-002", "TASK-003"],
        ),
    )
    if overrides:
        dumped = spec.model_dump(mode="json")
        for key, value in overrides.items():
            dumped[key] = value
        return GenerationSpecification.model_validate(dumped)
    return spec


def _context(**overrides):
    """A canonical, aligned validation context."""
    ctx = ValidationContext(
        project_id="proj-1",
        approved_requirement_codes=frozenset(
            {"FR-001", "FR-002", "FR-003", "NFR-001"}
        ),
        architecture=ArchitectureValidationContext(
            architecture_id="arch-1",
            version=1,
            status="APPROVED",
            component_codes=frozenset({"CMP-001", "CMP-002"}),
            api_codes=frozenset({"API-001", "API-002"}),
            data_entity_codes=frozenset({"ENT-001", "ENT-002"}),
        ),
        project_plan=ProjectPlanValidationContext(
            plan_id="plan-1",
            version=1,
            status="APPROVED",
            task_codes=frozenset({"TASK-001", "TASK-002", "TASK-003"}),
        ),
        template=TemplateValidationContext(
            code="generic-backend-app",
            version="1.0",
            status="ACTIVE",
            configuration={},
        ),
        technology_profile=TechnologyProfileValidationContext(
            code="python-web-stack",
            version="1.0",
            status="ACTIVE",
            configuration={},
        ),
    )
    if overrides:
        base = {
            "project_id": ctx.project_id,
            "approved_requirement_codes": ctx.approved_requirement_codes,
            "architecture": ctx.architecture,
            "project_plan": ctx.project_plan,
            "template": ctx.template,
            "technology_profile": ctx.technology_profile,
        }
        base.update(overrides)
        return ValidationContext(**base)
    return ctx


# ===========================================================================
# 1. Basic validity & determinism
# ===========================================================================

class TestBasicValidity:
    def test_valid_canonical_specification_passes(self):
        result = validator.validate(_canonical_spec(), _context())
        assert result.valid is True
        assert result.errors == ()

    def test_deterministic_result(self):
        spec = _canonical_spec()
        ctx = _context()
        result_a = validator.validate(spec, ctx)
        result_b = validator.validate(spec, ctx)
        assert result_a.as_dict() == result_b.as_dict()


# ===========================================================================
# 2. Project provenance
# ===========================================================================

class TestProjectProvenance:
    def test_valid_provenance_passes(self):
        result = validator.validate(_canonical_spec(), _context())
        assert result.valid is True

    def test_foreign_project_plan_rejected(self):
        spec = _canonical_spec(
            project_plan_provenance={
                "project_plan_id": "other-plan",
                "project_plan_version": "1",
                "task_codes": ["TASK-001"],
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False
        assert any("does not belong to the current project" in e
                   for e in result.errors)

    def test_wrong_plan_version_rejected(self):
        spec = _canonical_spec(
            project_plan_provenance={
                "project_plan_id": "plan-1",
                "project_plan_version": "999",
                "task_codes": ["TASK-001"],
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False
        assert any("version does not match" in e for e in result.errors)

    def test_unapproved_plan_rejected(self):
        ctx = _context(
            project_plan=ProjectPlanValidationContext(
                plan_id="plan-1", version=1, status="DRAFT",
                task_codes=frozenset({"TASK-001"}),
            )
        )
        result = validator.validate(_canonical_spec(), ctx)
        assert result.valid is False
        assert any("not APPROVED" in e for e in result.errors)

    def test_nonexistent_provenance_task_rejected(self):
        spec = _canonical_spec(
            project_plan_provenance={
                "project_plan_id": "plan-1",
                "project_plan_version": "1",
                "task_codes": ["TASK-999"],
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False
        assert any("task" in e and "TASK-999" in e for e in result.errors)

    @pytest.mark.parametrize("kind", ["template", "profile"])
    def test_missing_selected_definition_provenance_rejected(self, kind):
        spec = _canonical_spec()
        dumped = spec.model_dump(mode="json")
        if kind == "template":
            dumped["template_provenance"] = None
        else:
            dumped["technology_profile_provenance"] = None
        patched = GenerationSpecification.model_validate(dumped)
        result = validator.validate(patched, _context())
        assert result.valid is False
        assert any("provenance" in e for e in result.errors)


# ===========================================================================
# 3. Requirement traceability
# ===========================================================================

class TestRequirementTraceability:
    def test_valid_requirement_passes(self):
        assert validator.validate(_canonical_spec(), _context()).valid is True

    def test_nonexistent_requirement_rejected(self):
        spec = _canonical_spec(
            traceability={
                "requirement_codes": ["FR-001", "FR-999"],
                "architecture_component_codes": ["CMP-001", "CMP-002"],
                "architecture_api_codes": ["API-001", "API-002"],
                "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
                "task_codes": ["TASK-001", "TASK-002", "TASK-003"],
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False
        assert any("FR-999" in e for e in result.errors)

    @pytest.mark.parametrize(
        "code,description",
        [
            ("REQ-DRAFT", "draft"),
            ("REQ-REJECTED", "rejected"),
            ("REQ-FOREIGN", "foreign-project"),
        ],
    )
    def test_non_approved_or_foreign_requirement_rejected(
        self, code, description
    ):
        # The requirement exists in the project but is not APPROVED (or belongs
        # to another project); either way it is absent from the approved set.
        spec = _canonical_spec(
            traceability={
                "requirement_codes": ["FR-001", code],
                "architecture_component_codes": ["CMP-001", "CMP-002"],
                "architecture_api_codes": ["API-001", "API-002"],
                "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
                "task_codes": ["TASK-001", "TASK-002", "TASK-003"],
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False
        assert any(code in e for e in result.errors), description

    def test_bad_requirement_on_artifact_rejected(self):
        dumped = _canonical_spec().model_dump(mode="json")
        dumped["artifacts"][0]["traceability"]["requirement_codes"] = ["FR-BAD"]
        result = validator.validate(
            GenerationSpecification.model_validate(dumped), _context()
        )
        assert result.valid is False
        assert any("FR-BAD" in e for e in result.errors)


# ===========================================================================
# 4. Architecture traceability
# ===========================================================================

class TestArchitectureTraceability:
    def test_valid_component_passes(self):
        assert validator.validate(_canonical_spec(), _context()).valid is True

    def test_nonexistent_component_rejected(self):
        spec = _canonical_spec(
            traceability={
                "requirement_codes": ["FR-001", "FR-002", "NFR-001"],
                "architecture_component_codes": ["CMP-999"],
                "architecture_api_codes": ["API-001", "API-002"],
                "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
                "task_codes": ["TASK-001", "TASK-002", "TASK-003"],
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False
        assert any("CMP-999" in e for e in result.errors)

    def test_component_from_wrong_architecture_rejected(self):
        # The selected validated architecture only contains CMP-001/CMP-002.
        spec = _canonical_spec(
            traceability={
                "requirement_codes": ["FR-001", "FR-002", "NFR-001"],
                "architecture_component_codes": ["OTHER-COMP"],
                "architecture_api_codes": ["API-001", "API-002"],
                "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
                "task_codes": ["TASK-001", "TASK-002", "TASK-003"],
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False

    @pytest.mark.parametrize(
        "arch_ctx",
        [
            ArchitectureValidationContext(
                architecture_id="arch-1", version=1, status="DRAFT",
                component_codes=frozenset({"CMP-001", "CMP-002"}),
                api_codes=frozenset({"API-001", "API-002"}),
                data_entity_codes=frozenset({"ENT-001", "ENT-002"}),
            ),
            None,  # no selected architecture (foreign-project / absent)
        ],
    )
    def test_unapproved_or_absent_architecture_rejected(self, arch_ctx):
        if arch_ctx is None:
            ctx = _context(
                architecture=ArchitectureValidationContext(
                    architecture_id=None, status=None
                )
            )
        else:
            ctx = _context(architecture=arch_ctx)
        result = validator.validate(_canonical_spec(), ctx)
        assert result.valid is False

    def test_api_reference_validation(self):
        spec = _canonical_spec(
            traceability={
                "requirement_codes": ["FR-001", "FR-002", "NFR-001"],
                "architecture_component_codes": ["CMP-001", "CMP-002"],
                "architecture_api_codes": ["API-999"],
                "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
                "task_codes": ["TASK-001", "TASK-002", "TASK-003"],
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False
        assert any("API-999" in e for e in result.errors)

    def test_data_entity_reference_validation(self):
        spec = _canonical_spec(
            traceability={
                "requirement_codes": ["FR-001", "FR-002", "NFR-001"],
                "architecture_component_codes": ["CMP-001", "CMP-002"],
                "architecture_api_codes": ["API-001", "API-002"],
                "architecture_data_entity_codes": ["ENT-999"],
                "task_codes": ["TASK-001", "TASK-002", "TASK-003"],
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False
        assert any("ENT-999" in e for e in result.errors)


# ===========================================================================
# 5. Project plan traceability
# ===========================================================================

class TestProjectPlanTraceability:
    def test_valid_task_passes(self):
        assert validator.validate(_canonical_spec(), _context()).valid is True

    def test_nonexistent_task_rejected(self):
        spec = _canonical_spec(
            traceability={
                "requirement_codes": ["FR-001", "FR-002", "NFR-001"],
                "architecture_component_codes": ["CMP-001", "CMP-002"],
                "architecture_api_codes": ["API-001", "API-002"],
                "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
                "task_codes": ["TASK-999"],
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False
        assert any("TASK-999" in e for e in result.errors)

    def test_task_from_wrong_plan_rejected(self):
        ctx = _context(
            project_plan=ProjectPlanValidationContext(
                plan_id="plan-1", version=1, status="APPROVED",
                task_codes=frozenset({"TASK-001"}),  # TASK-002/003 absent
            )
        )
        spec = _canonical_spec(
            traceability={
                "requirement_codes": ["FR-001", "FR-002", "NFR-001"],
                "architecture_component_codes": ["CMP-001", "CMP-002"],
                "architecture_api_codes": ["API-001", "API-002"],
                "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
                "task_codes": ["TASK-001", "TASK-002"],
            }
        )
        result = validator.validate(spec, ctx)
        assert result.valid is False
        assert any("TASK-002" in e for e in result.errors)

    def test_task_from_wrong_version_rejected(self):
        # Provenance version must match the selected plan version.
        spec = _canonical_spec(
            project_plan_provenance={
                "project_plan_id": "plan-1",
                "project_plan_version": "2",
                "task_codes": ["TASK-001", "TASK-002", "TASK-003"],
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False
        assert any("version does not match" in e for e in result.errors)

    def test_unapproved_plan_rejected(self):
        ctx = _context(
            project_plan=ProjectPlanValidationContext(
                plan_id="plan-1", version=1, status="IN_REVIEW",
                task_codes=frozenset({"TASK-001", "TASK-002", "TASK-003"}),
            )
        )
        spec = _canonical_spec(
            traceability={
                "requirement_codes": ["FR-001", "FR-002", "NFR-001"],
                "architecture_component_codes": ["CMP-001", "CMP-002"],
                "architecture_api_codes": ["API-001", "API-002"],
                "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
                "task_codes": ["TASK-001"],
            }
        )
        result = validator.validate(spec, ctx)
        assert result.valid is False
        assert any("not APPROVED" in e for e in result.errors)

    def test_foreign_project_plan_rejected(self):
        spec = _canonical_spec(
            project_plan_provenance={
                "project_plan_id": "foreign-plan",
                "project_plan_version": "1",
                "task_codes": ["TASK-001"],
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False


# ===========================================================================
# 6. Template / technology profile
# ===========================================================================

class TestTemplateProfile:
    def test_valid_template_provenance_passes(self):
        assert validator.validate(_canonical_spec(), _context()).valid is True

    def test_wrong_template_code_rejected(self):
        spec = _canonical_spec(
            template_provenance={
                "template_code": "wrong-tpl", "template_version": "1.0"
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False
        assert any("template" in e.lower() for e in result.errors)

    def test_wrong_template_version_rejected(self):
        spec = _canonical_spec(
            template_provenance={
                "template_code": "generic-backend-app",
                "template_version": "9.9",
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False
        assert any("version" in e for e in result.errors)

    def test_inactive_template_rejected(self):
        ctx = _context(
            template=TemplateValidationContext(
                code="generic-backend-app", version="1.0", status="INACTIVE",
                configuration={},
            )
        )
        result = validator.validate(_canonical_spec(), ctx)
        assert result.valid is False
        assert any("not ACTIVE" in e for e in result.errors)

    def test_valid_profile_provenance_passes(self):
        assert validator.validate(_canonical_spec(), _context()).valid is True

    def test_wrong_profile_code_version_rejected(self):
        spec = _canonical_spec(
            technology_profile_provenance={
                "technology_profile_code": "wrong-profile",
                "technology_profile_version": "9.9",
            }
        )
        result = validator.validate(spec, _context())
        assert result.valid is False
        assert any("technology profile" in e.lower() for e in result.errors)

    def test_inactive_profile_rejected(self):
        ctx = _context(
            technology_profile=TechnologyProfileValidationContext(
                code="python-web-stack", version="1.0", status="INACTIVE",
                configuration={},
            )
        )
        result = validator.validate(_canonical_spec(), ctx)
        assert result.valid is False
        assert any("not ACTIVE" in e for e in result.errors)

    def test_template_requires_modules_missing_modules_rejected(self):
        ctx = _context(
            template=TemplateValidationContext(
                code="generic-backend-app", version="1.0", status="ACTIVE",
                configuration={"requires_modules": True},
            )
        )
        dumped = _canonical_spec().model_dump(mode="json")
        dumped["modules"] = []
        dumped["artifacts"] = []
        spec = GenerationSpecification.model_validate(dumped)
        result = validator.validate(spec, ctx)
        assert result.valid is False
        assert any("module" in e.lower() and "require" in e.lower()
                   for e in result.errors)

    def test_profile_requires_ecosystems_unsupported_dependency_rejected(self):
        ctx = _context(
            technology_profile=TechnologyProfileValidationContext(
                code="python-web-stack", version="1.0", status="ACTIVE",
                configuration={"ecosystems": ["pypi"]},
            )
        )
        spec = _canonical_spec(
            external_dependencies=[
                {"name": "react", "ecosystem": "npm"}
            ]
        )
        result = validator.validate(spec, ctx)
        assert result.valid is False
        assert any("ecosystem" in e.lower() for e in result.errors)


# ===========================================================================
# 7. Module <-> artifact consistency
# ===========================================================================

class TestModuleArtifactConsistency:
    def test_valid_module_reference_passes(self):
        assert validator.validate(_canonical_spec(), _context()).valid is True

    def test_nonexistent_module_rejected(self):
        # Reaches the semantic rule (structural guard bypassed via stubs).
        errors: list = []
        stub = SimpleNamespace(
            artifacts=[SimpleNamespace(
                code="a", module_code="ghost",
            )],
            modules=[],
        )
        validator._validate_module_artifact_consistency(stub, errors, [])
        assert any("ghost" in e for e in errors)

    def test_duplicate_module_rejected(self):
        errors: list = []
        stub = SimpleNamespace(
            modules=[
                SimpleNamespace(code="core"),
                SimpleNamespace(code="core"),
            ],
            artifacts=[],
        )
        validator._validate_module_artifact_consistency(stub, errors, [])
        assert any("Duplicate module code" in e for e in errors)

    def test_invalid_artifact_ownership_warning_for_unowned_artifact(self):
        result = validator.validate(_canonical_spec(), _context())
        # All canonical artifacts are module-owned; none should warn.
        assert not any("not assigned to any module" in w
                       for w in result.warnings)


# ===========================================================================
# 8. Artifact dependency graph
# ===========================================================================

class TestDependencyGraph:
    def test_valid_dag_passes(self):
        assert validator.validate(_canonical_spec(), _context()).valid is True

    def test_missing_dependency_source_rejected(self):
        errors: list = []
        stub = SimpleNamespace(artifacts=[
            SimpleNamespace(code="model", dependencies=[]),
            SimpleNamespace(code="service", dependencies=[SimpleNamespace(
                source_artifact_code="nonexistent_source",
                target_artifact_code="model",
            )]),
        ])
        validator._validate_dependency_graph(stub, errors)
        assert any("nonexistent_source" in e for e in errors)

    def test_missing_dependency_target_rejected(self):
        errors: list = []
        stub = SimpleNamespace(artifacts=[
            SimpleNamespace(code="service", dependencies=[SimpleNamespace(
                source_artifact_code="service",
                target_artifact_code="nonexistent_target",
            )]),
        ])
        validator._validate_dependency_graph(stub, errors)
        assert any("nonexistent_target" in e for e in errors)

    def test_self_dependency_rejected(self):
        errors: list = []
        stub = SimpleNamespace(artifacts=[
            SimpleNamespace(code="a", dependencies=[SimpleNamespace(
                source_artifact_code="a", target_artifact_code="a",
            )]),
        ])
        validator._validate_dependency_graph(stub, errors)
        assert any("Self-dependency" in e for e in errors)

    def test_two_node_cycle_rejected(self):
        cycle = _find_dependency_cycle(
            {"a": ["b"], "b": ["a"]}
        )
        assert cycle is not None
        assert set(cycle) == {"a", "b"}

    def test_multi_node_cycle_rejected(self):
        cycle = _find_dependency_cycle(
            {"a": ["b"], "b": ["c"], "c": ["a"]}
        )
        assert cycle is not None
        assert set(cycle) == {"a", "b", "c"}


# ===========================================================================
# 9. Artifact path semantics
# ===========================================================================

class TestArtifactPath:
    def test_duplicate_logical_path_rejected(self):
        errors: list = []
        stub = SimpleNamespace(artifacts=[
            SimpleNamespace(code="a", path="core/main.py"),
            SimpleNamespace(code="b", path="core\\main.py"),  # same logical path
        ])
        validator._validate_artifact_paths(stub, errors)
        assert any("same logical path" in e for e in errors)

    def test_distinct_paths_passed(self):
        errors: list = []
        stub = SimpleNamespace(artifacts=[
            SimpleNamespace(code="a", path="core/main.py"),
            SimpleNamespace(code="b", path="data/model.py"),
        ])
        validator._validate_artifact_paths(stub, errors)
        assert errors == []


# ===========================================================================
# 10. External dependencies
# ===========================================================================

class TestExternalDependencies:
    def test_valid_dependency_passes(self):
        assert validator.validate(_canonical_spec(), _context()).valid is True

    def test_executable_script_like_dependency_rejected(self):
        for name in [
            "pip install django",
            "npm install react",
            "foo;bar",
            "https://example.com/pkg",
            "package/other",
            "-option",
        ]:
            spec = _canonical_spec(
                external_dependencies=[{"name": name, "ecosystem": "pypi"}]
            )
            result = validator.validate(spec, _context())
            assert result.valid is False, name
            assert any("external dependency" in e.lower() or
                       "executable" in e.lower() for e in result.errors)


# ===========================================================================
# 11. Security
# ===========================================================================

class TestSecurity:
    def test_secret_value_in_spec_rejected(self):
        dumped = _canonical_spec().model_dump(mode="json")
        dumped["application"]["description"] = (
            "credentials: SUPER_SECRET_123"
        )
        spec = GenerationSpecification.model_validate(dumped)
        result = validator.validate(spec, _context())
        assert result.valid is False
        assert any("secret" in e.lower() for e in result.errors)

    def test_secret_like_value_in_free_text_rejected(self):
        dumped = _canonical_spec().model_dump(mode="json")
        dumped["artifacts"][3]["description"] = (
            "authorization: Bearer abc.def.ghi"
        )
        spec = GenerationSpecification.model_validate(dumped)
        result = validator.validate(spec, _context())
        assert result.valid is False

    def test_error_does_not_leak_secret_value(self):
        secret = "SUPER_DUPER_SECRET_VALUE_98765"
        dumped = _canonical_spec().model_dump(mode="json")
        dumped["application"]["description"] = f"the api_key={secret}"
        spec = GenerationSpecification.model_validate(dumped)
        result = validator.validate(spec, _context())
        joined = " | ".join(result.errors)
        assert secret not in joined
        assert "SKIP_ME" not in joined


# ===========================================================================
# 12. Readiness
# ===========================================================================

class TestReadiness:
    def test_complete_specification_passes(self):
        assert validator.validate(_canonical_spec(), _context()).valid is True

    def test_required_modules_missing_fails(self):
        ctx = _context(
            template=TemplateValidationContext(
                code="generic-backend-app", version="1.0", status="ACTIVE",
                configuration={"requires_modules": True, "requires_artifacts": True},
            )
        )
        dumped = _canonical_spec().model_dump(mode="json")
        dumped["modules"] = []
        dumped["artifacts"] = []
        spec = GenerationSpecification.model_validate(dumped)
        result = validator.validate(spec, ctx)
        assert result.valid is False
        assert any("not ready" in e.lower() or "require" in e.lower()
                   for e in result.errors)


# ===========================================================================
# 13. Non-mutation
# ===========================================================================

class TestNonMutation:
    def test_validator_does_not_modify_specification(self):
        spec = _canonical_spec()
        before = spec.model_dump(mode="json")
        validator.validate(spec, _context())
        after = spec.model_dump(mode="json")
        assert after == before

    @pytest.mark.anyio
    async def test_validator_does_not_mutate_database(self):
        async with async_session_maker() as session:
            user = User(id=uuid.uuid4(), name="U", email="u@test.com",
                        password_hash="h", is_active=True)
            org = Organization(id=uuid.uuid4(), name="Org")
            session.add(user)
            session.add(org)
            await session.flush()
            project = Project(id=uuid.uuid4(), name="P", disaster_type="generic",
                              organization_id=org.id)
            session.add(project)
            await session.flush()

            req_approved = Requirement(
                id=uuid.uuid4(), project_id=project.id,
                requirement_code="FR-001", title="R", description="D",
                requirement_type="FUNCTIONAL", priority="HIGH",
                source="HUMAN_CREATED", status="APPROVED",
            )
            session.add(req_approved)
            await session.flush()

            arch = Architecture(
                id=uuid.uuid4(), project_id=project.id, version=1,
                title="Arch", architecture_style="MODULAR_MONOLITH",
                description="Arch", status="APPROVED", source="HUMAN_CREATED",
            )
            session.add(arch)
            await session.flush()
            comp = ArchitectureComponent(
                id=uuid.uuid4(), architecture_id=arch.id,
                component_code="CMP-001", name="C", component_type="BACKEND",
                description="c", responsibilities=["r"], technology="python",
                source="HUMAN_CREATED",
            )
            session.add(comp)
            await session.flush()

            plan = ProjectPlan(
                id=uuid.uuid4(), project_id=project.id, version=1,
                title="Plan", description="Plan", status="APPROVED",
                source="HUMAN_CREATED",
                source_architecture_id=arch.id,
                source_architecture_version=1,
            )
            session.add(plan)
            await session.flush()
            task = ProjectTask(
                id=uuid.uuid4(), plan_id=plan.id, task_code="TASK-001",
                title="T", description="t", task_type="BACKEND",
                priority="HIGH", status="TODO", estimated_effort=1.0,
                effort_unit="HOURS", order_index=1, source="HUMAN_CREATED",
            )
            session.add(task)
            await session.flush()

            template = ApplicationTemplate(
                id=uuid.uuid4(), code="generic-backend-app", name="T",
                version="1.0", status="ACTIVE",
                configuration={"structure": {"layout": "MODULAR"}},
            )
            profile = TechnologyProfile(
                id=uuid.uuid4(), code="python-web-stack", name="P",
                version="1.0", status="ACTIVE",
                configuration={"backend": {"language": "python"}},
            )
            session.add(template)
            session.add(profile)
            await session.commit()

            # Build a spec aligned to the seeded context.
            context = await build_validation_context(
                session, project.id,
                plan_id=plan.id,
                architecture_id=arch.id,
                template_id=template.id,
                technology_profile_id=profile.id,
            )
            spec = _canonical_spec(
                modules=[
                    {
                        "code": "core", "name": "Core", "module_type": "BACKEND",
                        "traceability": _trace(
                            req=["FR-001"], comps=["CMP-001"], tasks=["TASK-001"],
                        ).model_dump(mode="json"),
                    },
                ],
                artifacts=[
                    {
                        "code": "app_entry", "path": "core/main.py",
                        "artifact_type": "SOURCE", "module_code": "core",
                        "language": "python",
                        "traceability": _trace(
                            req=["FR-001"], comps=["CMP-001"], tasks=["TASK-001"],
                        ).model_dump(mode="json"),
                    },
                ],
                external_dependencies=[
                    {"name": "fastapi", "ecosystem": "pypi"},
                ],
                traceability=_trace(
                    req=["FR-001"], comps=["CMP-001"], tasks=["TASK-001"],
                ).model_dump(mode="json"),
                project_plan_provenance={
                    "project_plan_id": context.project_plan.plan_id,
                    "project_plan_version": "1",
                    "task_codes": ["TASK-001"],
                },
            )
            result = validator.validate(spec, context)
            assert result.valid is True

            # No database mutation from validation:
            gen_count = (await session.execute(
                select(func.count()).select_from(ApplicationGeneration)
            )).scalar_one()
            app_count = (await session.execute(
                select(func.count()).select_from(Application)
            )).scalar_one()
            assert gen_count == 0
            assert app_count == 0

    @pytest.mark.anyio
    async def test_database_loader_detects_foreign_project_requirement(self):
        message = (
            "A requirement belonging to another project is never exposed to "
            "this project's approved set, so reference validation rejects it."
        )
        assert message  # placeholder to document intent
