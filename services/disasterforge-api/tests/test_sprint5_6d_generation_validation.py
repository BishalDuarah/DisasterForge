"""
Sprint 5.6D — Generation Specification Validation Integration Test Suite.

Verifies that the orchestration layer connects the Sprint 5.6C
``GenerationSpecification`` and the Sprint 5.6B authoritative
``GenerationContext`` to the existing Sprint 5.4A semantic validator and
returns the structured ``ValidationResult``:

    GenerationContext
        -> GenerationContext snapshot projection
        -> GenerationSpecificationValidator.validate(...)   (existing validator)
        -> VALIDATION stage                            (returns ValidationResult)
        -> STOP                                     (no later stages)

Coverage:

  A.  Dependency injection: the existing validator is injected, never built
      inside the orchestrator; the module singleton is the default.
  B.  Valid specification: returns ``ValidationResult(valid=True)`` with
      warnings preserved (warnings never converted to errors).
  C.  Invalid specification: returns ``ValidationResult(valid=False)`` with
      validator errors; semantic invalidity never raises.
  D.  Requirement traceability violations are reported through the boundary.
  E.  Architecture traceability violations are reported through the boundary.
  F.  Task traceability violations are reported through the boundary.
  G.  Dependency cycles cannot reach the semantic validator (the 5.3A schema
      rejects cycles at construction; the boundary adds no cycle logic).
  H.  Template compatibility: template-driven structural requirements are
      enforced by the existing validator through the boundary.
  I.  Secret safety: secret-like values are rejected without leaking the
      matched value.
  J.  Provenance alignment: a specification authored for one project is
      rejected by another project's context.
  K.  Determinism: identical inputs always produce identical results.
  L.  No mutation: neither the specification nor the context is modified.
  M.  No scaffolding is invoked by the validation stage.
  N.  No persistence is performed by the validation stage (no DB rows).
  O.  No evaluation is invoked by the validation stage.
  P.  No LLM/provider/agent interaction occurs during the validation stage.
  Q.  Disaster neutrality: no flood/disaster-specific branching is added.
      The ``orchestrate()`` boundary is connected (Sprint 5.6F) and the
      Alembic head remains ``7a3e5b91c2d4``.

No Gemini integration, no filesystem writes, and no database access are
required by the validation-stage operation itself.
"""
from __future__ import annotations

import ast
import inspect
import json
import re
import uuid
from contextlib import ExitStack
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
import pydantic
from sqlalchemy import func, select
from unittest.mock import AsyncMock, patch

from ai_engine.agents.generation import GenerationSpecificationAgent
from ai_engine.providers.mock import MockProvider
from app.db.session import async_session_maker
from app.models.application import Application, ApplicationArtifact, ApplicationModule
from app.models.application_generation import ApplicationGeneration
from app.schemas.generation_specification import GenerationSpecification
from app.services.application_generation import (
    ApplicationGenerationService,
)
from app.services.generation_context import (
    GenerationContextService,
    GenerationProjectNotFoundError,
)
from app.services.generation_orchestrator import (
    ApplicationGenerationOrchestrator,
    GenerationContext,
    GenerationRequest,
    to_validation_context,
)
from app.services.generation_validator import (
    GenerationSpecificationValidator,
    ValidationResult,
    ValidationContext,
    generation_specification_validator,
)
from app.services.scaffolding_evaluation import ScaffoldingEvaluator
from app.services.scaffolding_lifecycle import ScaffoldingLifecycleService

from tests.fixtures.generation_fixtures import (
    INVALID_CIRCULAR_DEPENDENCY,
    SPECIFICATION_INPUT,
    SPECIFICATION_OUTPUT,
)


# =====================================================================
# Deterministic fakes and collaborators
# =====================================================================

class _FakeSpecificationAgent:
    """Stand-in for GenerationSpecificationAgent (never invoked)."""

    agent_version = "generation-specification-v1"
    prompt_version = "1.0"


class _FakeGenerationService(ApplicationGenerationService):
    """Stand-in for the generation persistence service (never invoked)."""

    def __init__(self) -> None:
        pass


class _FakeScaffoldingService(ScaffoldingLifecycleService):
    """Stand-in for the scaffolding lifecycle service (never invoked)."""

    def __init__(self) -> None:
        pass


class _FakeScaffoldingEvaluator(ScaffoldingEvaluator):
    """Stand-in for the pure scaffolding evaluator (never invoked)."""


class _RecordingValidator(GenerationSpecificationValidator):
    """A real validator subclass that records validation calls without
    reaching the semantic rules (used to observe the validation boundary)."""

    def __init__(
        self,
        result: Optional[ValidationResult] = None,
        error: Optional[Exception] = None,
    ) -> None:
        super().__init__()
        self.result = result if result is not None else ValidationResult(valid=True)
        self.error = error
        self.calls = 0
        self.received: List[Any] = []

    def validate(
        self, spec: GenerationSpecification, context: ValidationContext
    ) -> ValidationResult:
        self.calls += 1
        self.received.append((spec, context))
        if self.error is not None:
            raise self.error
        return self.result


def _orchestrator_module():
    return __import__("app.services.generation_orchestrator", fromlist=["x"])


def _canonical_specification() -> GenerationSpecification:
    """Deterministic valid specification derived from the canonical fixture."""
    payload = json.loads(json.dumps(SPECIFICATION_OUTPUT))
    payload.pop("_metadata", None)
    return GenerationSpecification.model_validate(payload)


def _spec_with(**top_level_overrides: Any) -> GenerationSpecification:
    """Build a specification from the canonical fixture with top-level
    payload replacements applied (e.g. ``traceability=...``)."""
    payload = json.loads(json.dumps(SPECIFICATION_OUTPUT))
    payload.pop("_metadata", None)
    for key, value in top_level_overrides.items():
        payload[key] = value
    return GenerationSpecification.model_validate(payload)


def _valid_context(**snapshot_overrides: Any) -> GenerationContext:
    """Authoritative context reused from the canonical agent fixture.
    ``snapshot_overrides`` replaces top-level snapshot payloads, e.g.
    ``template=...``, ``project_plan=...``."""
    payload = SPECIFICATION_INPUT.model_dump(mode="json")
    for key, value in snapshot_overrides.items():
        payload[key] = value
    return GenerationContext.model_validate(payload)


def _other_project_context() -> GenerationContext:
    """Context for a different project: its approved sources do not match the
    provenance/traceability of the canonical specification."""
    return _valid_context(
        project={
            **SPECIFICATION_INPUT.project.model_dump(mode="json"),
            "project_id": "proj-other-001",
            "project_name": "Another Project",
        },
        architecture={
            **SPECIFICATION_INPUT.architecture.model_dump(mode="json"),
            "architecture_id": "arch-other-001",
            "components": [],
            "apis": [],
            "data_entities": [],
        },
        project_plan={
            **SPECIFICATION_INPUT.project_plan.model_dump(mode="json"),
            "plan_id": "plan-other-001",
            "plan_version": "2.0",
            "tasks": [],
        },
        template={
            **SPECIFICATION_INPUT.template.model_dump(mode="json"),
            "template_code": "other-template",
            "template_version": "2.0",
        },
        technology_profile={
            **SPECIFICATION_INPUT.technology_profile.model_dump(mode="json"),
            "technology_profile_code": "other-profile",
            "technology_profile_version": "2.0",
        },
    )


def _make_orchestrator(
    agent: Any = None,
    gen_service: Any = None,
    scaffold_service: Any = None,
    evaluator: Any = None,
    validator: Optional[GenerationSpecificationValidator] = None,
) -> ApplicationGenerationOrchestrator:
    return ApplicationGenerationOrchestrator(
        specification_agent=agent or _FakeSpecificationAgent(),
        generation_service=gen_service or _FakeGenerationService(),
        scaffolding_service=scaffold_service or _FakeScaffoldingService(),
        scaffolding_evaluator=evaluator or _FakeScaffoldingEvaluator(),
        specification_validator=validator,
    )


def _valid_request(**overrides: Any) -> GenerationRequest:
    data: Dict[str, Any] = {
        "project_id": uuid.uuid4(),
        "source_plan_id": uuid.uuid4(),
        "template_id": uuid.uuid4(),
        "technology_profile_id": uuid.uuid4(),
        "workspace_root": "workspaces/generated-app",
        "user_request": "Generate the application.",
    }
    data.update(overrides)
    return GenerationRequest(**data)


# =====================================================================
# A. Dependency injection
# =====================================================================

class TestValidationDependencyInjection:
    @pytest.mark.asyncio
    async def test_existing_validator_can_be_injected(self):
        validator = _RecordingValidator(result=ValidationResult(valid=True))
        orchestrator = _make_orchestrator(validator=validator)
        assert orchestrator.specification_validator is validator
        assert isinstance(
            orchestrator.specification_validator, GenerationSpecificationValidator
        )
        await orchestrator.validate_specification(
            _canonical_specification(), _valid_context()
        )
        assert validator.calls == 1

    def test_validator_defaults_to_module_singleton(self):
        orchestrator = _make_orchestrator()
        assert orchestrator.specification_validator is generation_specification_validator

    def test_all_collaborators_required_by_constructor(self):
        with pytest.raises(TypeError):
            ApplicationGenerationOrchestrator(specification_agent=object())
        with pytest.raises(TypeError):
            ApplicationGenerationOrchestrator(
                specification_agent=object(),
                generation_service=object(),
                scaffolding_service=object(),
            )

    def test_init_never_constructs_validator_infrastructure(self):
        source = inspect.getsource(ApplicationGenerationOrchestrator.__init__)
        for token in (
            "build_validation_context",
            "validate_specification_against_database",
            "async_session_maker",
            "MockProvider",
            "api_key",
        ):
            assert token not in source, f"validator token present in init: {token}"

    def test_validator_not_in_collaborators_boundary(self):
        validator = _RecordingValidator()
        orchestrator = _make_orchestrator(validator=validator)
        assert validator not in orchestrator.collaborators
        assert orchestrator.collaborators == (
            orchestrator.specification_agent,
            orchestrator.generation_service,
            orchestrator.scaffolding_service,
            orchestrator.scaffolding_evaluator,
        )


# =====================================================================
# B. Valid specification (returns a ValidationResult)
# =====================================================================

class TestValidSpecification:
    @pytest.mark.asyncio
    async def test_validate_specification_returns_validation_result(self):
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _canonical_specification(), _valid_context()
        )
        assert isinstance(result, ValidationResult)
        assert result.valid is True
        assert result.errors == ()
        assert isinstance(result.warnings, tuple)

    @pytest.mark.asyncio
    async def test_valid_specification_with_warnings_preserved(self):
        artifacts = json.loads(json.dumps(SPECIFICATION_OUTPUT["artifacts"]))
        del artifacts[0]["module_code"]
        spec = _spec_with(artifacts=artifacts)
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(spec, _valid_context())
        assert result.valid is True
        assert result.errors == ()
        assert len(result.warnings) >= 1
        assert any("not assigned to any module" in w for w in result.warnings)

    @pytest.mark.asyncio
    async def test_canonical_specification_validates_against_matching_context(self):
        spec = _canonical_specification()
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(spec, _valid_context())
        assert result.valid is True

    def test_validate_specification_is_async_boundary(self):
        assert inspect.iscoroutinefunction(
            ApplicationGenerationOrchestrator.validate_specification
        )

    @pytest.mark.asyncio
    async def test_boundary_returns_validator_result_unchanged(self):
        expected = ValidationResult(
            valid=False, errors=("custom-error",), warnings=("custom-warning",)
        )
        validator = _RecordingValidator(result=expected)
        orchestrator = _make_orchestrator(validator=validator)
        result = await orchestrator.validate_specification(
            _canonical_specification(), _valid_context()
        )
        assert result is expected
        assert result.as_dict()["errors"] == ["custom-error"]


# =====================================================================
# C. Invalid specification (valid=False, never raises)
# =====================================================================

class TestInvalidSpecification:
    def _unapproved_requirement_spec(self) -> GenerationSpecification:
        trace = json.loads(json.dumps(SPECIFICATION_OUTPUT["traceability"]))
        trace["requirement_codes"] = ["FR-001", "FR-999"]
        return _spec_with(traceability=trace)

    @pytest.mark.asyncio
    async def test_semantically_invalid_spec_returns_invalid_result(self):
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            self._unapproved_requirement_spec(), _valid_context()
        )
        assert result.valid is False
        assert result.errors
        assert all(isinstance(e, str) for e in result.errors)
        assert result.as_dict() == {
            "valid": False,
            "errors": list(result.errors),
            "warnings": list(result.warnings),
        }

    @pytest.mark.asyncio
    async def test_invalidity_never_raises(self):
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            self._unapproved_requirement_spec(), _valid_context()
        )
        assert result.valid is False

    @pytest.mark.asyncio
    async def test_validator_exceptions_never_swallowed(self):
        marker = RuntimeError("semantic validator exploded")
        validator = _RecordingValidator(error=marker)
        orchestrator = _make_orchestrator(validator=validator)
        with pytest.raises(RuntimeError) as exc_info:
            await orchestrator.validate_specification(
                _canonical_specification(), _valid_context()
            )
        assert exc_info.value is marker

    def test_no_duplicate_semantic_rules_in_method(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.validate_specification
        )
        for token in (
            "errors.append",
            "_find_dependency_cycle",
            "SecretDetectedError",
            "CircularDependencyError",
            "check_generation_readiness",
            "validate_specification_against_database",
            "model_dump",
        ):
            assert token not in source, f"duplicate semantic token: {token}"
        assert "to_validation_context(" in source
        assert ".validate(" in source


# =====================================================================
# D. Requirement traceability
# =====================================================================

class TestRequirementTraceability:
    @pytest.mark.asyncio
    async def test_unapproved_requirement_reference_reported(self):
        trace = json.loads(json.dumps(SPECIFICATION_OUTPUT["traceability"]))
        trace["requirement_codes"] = ["FR-001", "FR-999"]
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _spec_with(traceability=trace), _valid_context()
        )
        assert result.valid is False
        assert any("requirement 'FR-999'" in e for e in result.errors)

    @pytest.mark.asyncio
    async def test_approved_requirement_reference_accepted(self):
        trace = json.loads(json.dumps(SPECIFICATION_OUTPUT["traceability"]))
        trace["requirement_codes"] = ["FR-001", "FR-002", "FR-003", "NFR-001"]
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _spec_with(traceability=trace), _valid_context()
        )
        assert result.valid is True


# =====================================================================
# E. Architecture traceability
# =====================================================================

class TestArchitectureTraceability:
    @pytest.mark.asyncio
    async def test_unknown_component_reference_reported(self):
        trace = json.loads(json.dumps(SPECIFICATION_OUTPUT["traceability"]))
        trace["architecture_component_codes"] = ["CMP-001", "CMP-999"]
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _spec_with(traceability=trace), _valid_context()
        )
        assert result.valid is False
        assert any("component 'CMP-999'" in e for e in result.errors)

    @pytest.mark.asyncio
    async def test_unknown_api_reference_reported(self):
        trace = json.loads(json.dumps(SPECIFICATION_OUTPUT["traceability"]))
        trace["architecture_api_codes"] = ["API-001", "API-999"]
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _spec_with(traceability=trace), _valid_context()
        )
        assert result.valid is False
        assert any("API 'API-999'" in e for e in result.errors)

    @pytest.mark.asyncio
    async def test_unknown_data_entity_reference_reported(self):
        trace = json.loads(json.dumps(SPECIFICATION_OUTPUT["traceability"]))
        trace["architecture_data_entity_codes"] = ["ENT-001", "ENT-999"]
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _spec_with(traceability=trace), _valid_context()
        )
        assert result.valid is False
        assert any("data entity 'ENT-999'" in e for e in result.errors)


# =====================================================================
# F. Task traceability
# =====================================================================

class TestTaskTraceability:
    @pytest.mark.asyncio
    async def test_unknown_task_reference_reported(self):
        trace = json.loads(json.dumps(SPECIFICATION_OUTPUT["traceability"]))
        trace["task_codes"] = ["TASK-001", "TASK-999"]
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _spec_with(traceability=trace), _valid_context()
        )
        assert result.valid is False
        assert any("task 'TASK-999'" in e for e in result.errors)

    @pytest.mark.asyncio
    async def test_known_task_reference_accepted(self):
        trace = json.loads(json.dumps(SPECIFICATION_OUTPUT["traceability"]))
        trace["task_codes"] = ["TASK-001", "TASK-002", "TASK-003"]
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _spec_with(traceability=trace), _valid_context()
        )
        assert result.valid is True


# =====================================================================
# G. Dependency cycle cannot reach the semantic validator
# =====================================================================

class TestDependencyCycle:
    def test_cycle_rejected_at_construction_by_schema(self):
        payload = json.loads(json.dumps(INVALID_CIRCULAR_DEPENDENCY))
        payload.pop("_metadata", None)
        with pytest.raises(pydantic.ValidationError) as exc_info:
            GenerationSpecification.model_validate(payload)
        assert any(
            "Circular dependency detected" in str(err.get("msg", ""))
            for err in exc_info.value.errors()
        )

    @pytest.mark.asyncio
    async def test_agent_rejects_cycle_before_validation_stage(self):
        provider = MockProvider(mode="CIRCULAR_DEPENDENCY")
        agent = GenerationSpecificationAgent(provider=provider)
        orchestrator = _make_orchestrator(agent=agent)
        with pytest.raises(Exception) as exc_info:
            await orchestrator.generate_specification(_valid_context())
        assert not isinstance(exc_info.value, ValidationResult)

    def test_boundary_adds_no_cycle_logic(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.validate_specification
        ).lower()
        for token in ("_find_dependency_cycle", "circular", "kahn", "topological"):
            assert token not in source, f"cycle logic leaked: {token}"


# =====================================================================
# H. Template compatibility
# =====================================================================

class TestTemplateCompatibility:
    @pytest.mark.asyncio
    async def test_missing_required_artifact_type_reported(self):
        template = {
            **SPECIFICATION_INPUT.template.model_dump(mode="json"),
            "configuration": {
                "requires_modules": True,
                "required_artifact_types": ["SOURCE", "PROJECTION"],
            },
        }
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _canonical_specification(), _valid_context(template=template)
        )
        assert result.valid is False
        assert any("artifact of type 'PROJECTION'" in e for e in result.errors)

    @pytest.mark.asyncio
    async def test_matching_required_artifact_types_accepted(self):
        template = {
            **SPECIFICATION_INPUT.template.model_dump(mode="json"),
            "configuration": {
                "requires_modules": True,
                "required_artifact_types": [
                    "SOURCE", "CONFIGURATION", "DATABASE", "TEST",
                ],
            },
        }
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _canonical_specification(), _valid_context(template=template)
        )
        assert result.valid is True


# =====================================================================
# I. Secret safety
# =====================================================================

class TestSecretSafety:
    @pytest.mark.asyncio
    async def test_secret_like_values_rejected_without_leak(self):
        secret_value = "s3cr3t-value-xyz"
        artifacts = json.loads(json.dumps(SPECIFICATION_OUTPUT["artifacts"]))
        artifacts[0]["description"] = f"Configured with password = {secret_value}"
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _spec_with(artifacts=artifacts), _valid_context()
        )
        assert result.valid is False
        assert any("secret" in e.lower() for e in result.errors)
        assert secret_value not in " ".join(result.errors)
        assert secret_value not in " ".join(result.warnings)


# =====================================================================
# J. Provenance alignment / project isolation
# =====================================================================

class TestProvenanceAlignment:
    @pytest.mark.asyncio
    async def test_spec_from_other_project_context_is_rejected(self):
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _canonical_specification(), _other_project_context()
        )
        assert result.valid is False
        assert result.errors
        joined = " ".join(result.errors)
        assert "does not belong to the current project" in joined
        assert "does not match" in joined
        assert "not present in the selected approved" in joined

    @pytest.mark.asyncio
    async def test_same_spec_accepted_by_its_matching_context(self):
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _canonical_specification(), _valid_context()
        )
        assert result.valid is True

    @pytest.mark.asyncio
    async def test_plan_provenance_mismatch_reported(self):
        plan = {
            **SPECIFICATION_INPUT.project_plan.model_dump(mode="json"),
            "plan_id": "plan-other-001",
        }
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _canonical_specification(), _valid_context(project_plan=plan)
        )
        assert result.valid is False
        assert any(
            "does not belong to the current project" in e for e in result.errors
        )

    @pytest.mark.asyncio
    async def test_template_and_profile_provenance_mismatch_reported(self):
        template = {
            **SPECIFICATION_INPUT.template.model_dump(mode="json"),
            "template_code": "other-template",
        }
        profile = {
            **SPECIFICATION_INPUT.technology_profile.model_dump(mode="json"),
            "technology_profile_code": "other-profile",
        }
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _canonical_specification(),
            _valid_context(template=template, technology_profile=profile),
        )
        assert result.valid is False
        joined = " ".join(result.errors)
        assert "Template provenance code does not match" in joined
        assert "Technology profile provenance code does not match" in joined

    def test_context_conversion_is_orm_free_projection(self):
        vctx = to_validation_context(_valid_context())
        assert isinstance(vctx, ValidationContext)
        assert vctx.project_id == SPECIFICATION_INPUT.project.project_id
        assert vctx.approved_requirement_codes == {
            r.requirement_code for r in SPECIFICATION_INPUT.requirements
        }
        assert vctx.architecture.architecture_id == (
            SPECIFICATION_INPUT.architecture.architecture_id
        )
        assert vctx.architecture.status == "APPROVED"
        assert vctx.architecture.component_codes == {"CMP-001", "CMP-002"}
        assert vctx.architecture.api_codes == {"API-001", "API-002"}
        assert vctx.project_plan.plan_id == "plan-sample-001"
        assert vctx.project_plan.version == "1.0"
        assert vctx.project_plan.status == "APPROVED"
        assert vctx.project_plan.task_codes == {"TASK-001", "TASK-002", "TASK-003"}
        assert vctx.template.code == "generic-backend-app"
        assert vctx.template.version == "1.0"
        assert vctx.template.status == "ACTIVE"
        assert vctx.technology_profile.code == "python-web-stack"
        assert vctx.technology_profile.version == "1.0"
        assert vctx.technology_profile.status == "ACTIVE"


# =====================================================================
# K. Determinism
# =====================================================================

class TestDeterminism:
    @pytest.mark.asyncio
    async def test_repeated_validation_is_identical(self):
        spec = _canonical_specification()
        context = _valid_context()
        orchestrator = _make_orchestrator()

        first = await orchestrator.validate_specification(spec, context)
        second = await orchestrator.validate_specification(spec, context)

        assert first == second
        assert first.as_dict() == second.as_dict()

    @pytest.mark.asyncio
    async def test_fresh_orchestrators_produce_identical_results(self):
        spec = _canonical_specification()
        context = _valid_context()
        result_a = await _make_orchestrator().validate_specification(spec, context)
        result_b = await _make_orchestrator().validate_specification(spec, context)
        assert result_a.as_dict() == result_b.as_dict()

    @pytest.mark.asyncio
    async def test_boundary_matches_direct_validator_invocation(self):
        spec = _canonical_specification()
        context = _valid_context()
        result = await _make_orchestrator().validate_specification(spec, context)
        direct = generation_specification_validator.validate(
            spec, to_validation_context(context)
        )
        assert result == direct


# =====================================================================
# L. No mutation
# =====================================================================

class TestNoMutation:
    @pytest.mark.asyncio
    async def test_specification_never_mutated(self):
        spec = _canonical_specification()
        context = _valid_context()
        spec_before = spec.model_dump(mode="json")
        orchestrator = _make_orchestrator()
        await orchestrator.validate_specification(spec, context)
        assert spec.model_dump(mode="json") == spec_before

    @pytest.mark.asyncio
    async def test_context_never_mutated(self):
        spec = _canonical_specification()
        context = _valid_context()
        context_before = context.model_dump(mode="json")
        orchestrator = _make_orchestrator()
        await orchestrator.validate_specification(spec, context)
        assert context.model_dump(mode="json") == context_before

    @pytest.mark.asyncio
    async def test_invalid_specification_never_mutated(self):
        trace = json.loads(json.dumps(SPECIFICATION_OUTPUT["traceability"]))
        trace["requirement_codes"] = ["FR-001", "FR-999"]
        spec = _spec_with(traceability=trace)
        spec_before = spec.model_dump(mode="json")
        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(spec, _valid_context())
        assert result.valid is False
        assert spec.model_dump(mode="json") == spec_before


# =====================================================================
# M. No scaffolding
# =====================================================================

class TestNoScaffolding:
    @pytest.mark.asyncio
    async def test_scaffolding_entry_points_never_invoked(self):
        orchestrator = _make_orchestrator()
        with ExitStack() as stack:
            mocks = [
                stack.enter_context(
                    patch.object(
                        ScaffoldingLifecycleService,
                        name,
                        new=AsyncMock(
                            side_effect=AssertionError("scaffolding invoked")
                        ),
                    )
                )
                for name in ("scaffold_generation", "generate")
            ]
            await orchestrator.validate_specification(
                _canonical_specification(), _valid_context()
            )
        for mock in mocks:
            mock.assert_not_awaited()

    def test_method_has_no_scaffolding_references(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.validate_specification
        )
        for token in (
            "ScaffoldingEngine",
            "TemplateArtifactRenderer",
            "ApplicationDirectoryAssembler",
            "SafeFileWriter",
            "DependencyManifestGenerator",
            "engine.scaffold",
            "scaffold(",
        ):
            assert token not in source, f"scaffolding token present: {token}"


# =====================================================================
# N. No persistence
# =====================================================================

class TestNoPersistence:
    @pytest.mark.asyncio
    async def test_no_persistence_records_created(self):
        persistence_models = (
            ApplicationGeneration,
            Application,
            ApplicationModule,
            ApplicationArtifact,
        )
        async with async_session_maker() as session:
            for model in persistence_models:
                count = (
                    await session.execute(
                        select(func.count()).select_from(model)
                    )
                ).scalar_one()
                assert count == 0, f"{model.__name__} not empty before run"

        orchestrator = _make_orchestrator()
        result = await orchestrator.validate_specification(
            _canonical_specification(), _valid_context()
        )
        assert result.valid is True

        async with async_session_maker() as session:
            for model in persistence_models:
                count = (
                    await session.execute(
                        select(func.count()).select_from(model)
                    )
                ).scalar_one()
                assert count == 0, f"{model.__name__} created by validation stage"

    @pytest.mark.asyncio
    async def test_no_persistence_service_calls(self):
        orchestrator = _make_orchestrator()
        with ExitStack() as stack:
            mocks = [
                stack.enter_context(
                    patch.object(
                        ApplicationGenerationService,
                        name,
                        new=AsyncMock(
                            side_effect=AssertionError("persistence invoked")
                        ),
                    )
                )
                for name in (
                    "start_generation",
                    "complete_generation",
                    "fail_generation",
                    "validate_persisted_generation",
                    "validate_specification",
                    "check_generation_readiness",
                )
            ]
            await orchestrator.validate_specification(
                _canonical_specification(), _valid_context()
            )
        for mock in mocks:
            mock.assert_not_awaited()

    def test_method_and_conversion_have_no_database_references(self):
        combined = (
            inspect.getsource(
                ApplicationGenerationOrchestrator.validate_specification
            )
            + inspect.getsource(to_validation_context)
        )
        for token in (
            "async_session_maker",
            "AsyncSession",
            "session.execute",
            "commit(",
            "create_async_engine",
            "ApplicationGeneration",
            "ApplicationModule",
            "ApplicationArtifact",
            "create_application",
        ):
            assert token not in combined, f"persistence token present: {token}"


# =====================================================================
# O. No evaluation
# =====================================================================

class TestNoEvaluation:
    @pytest.mark.asyncio
    async def test_evaluator_never_invoked(self):
        orchestrator = _make_orchestrator()
        with patch.object(
            ScaffoldingEvaluator,
            "evaluate",
            new=AsyncMock(side_effect=AssertionError("evaluation invoked")),
        ) as evaluate_mock:
            await orchestrator.validate_specification(
                _canonical_specification(), _valid_context()
            )
        evaluate_mock.assert_not_awaited()

    def test_method_has_no_evaluation_references(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.validate_specification
        )
        for token in ("ScaffoldingEvaluator", "evaluate(", "reproducibility"):
            assert token not in source, f"evaluation token present: {token}"


# =====================================================================
# P. No LLM / provider / agent interaction
# =====================================================================

class TestNoLlmOrAgentInteraction:
    @pytest.mark.asyncio
    async def test_provider_never_reached_directly(self):
        orchestrator = _make_orchestrator()
        with patch.object(
            MockProvider,
            "generate_structured",
            new=AsyncMock(side_effect=AssertionError("provider reached directly")),
        ) as provider_mock:
            result = await orchestrator.validate_specification(
                _canonical_specification(), _valid_context()
            )
        provider_mock.assert_not_awaited()
        assert result.valid is True

    @pytest.mark.asyncio
    async def test_specification_agent_never_invoked(self):
        orchestrator = _make_orchestrator()
        with patch.object(
            GenerationSpecificationAgent,
            "execute",
            new=AsyncMock(side_effect=AssertionError("agent invoked")),
        ) as agent_mock:
            result = await orchestrator.validate_specification(
                _canonical_specification(), _valid_context()
            )
        agent_mock.assert_not_awaited()
        assert result.valid is True

    @pytest.mark.asyncio
    async def test_generate_specification_never_invoked(self):
        orchestrator = _make_orchestrator()
        with patch.object(
            ApplicationGenerationOrchestrator,
            "generate_specification",
            new=AsyncMock(side_effect=AssertionError("specification stage invoked")),
        ) as spec_mock:
            result = await orchestrator.validate_specification(
                _canonical_specification(), _valid_context()
            )
        spec_mock.assert_not_awaited()
        assert result.valid is True

    def test_method_has_no_provider_calls(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.validate_specification
        ).lower()
        for token in (
            "generate_structured",
            "llmprovider",
            "mockprovider",
            "geminiprovider",
            "get_llm_provider",
            "provider.",
        ):
            assert token not in source, f"provider token present: {token}"

    def test_module_has_no_provider_imports(self):
        source = inspect.getsource(_orchestrator_module())
        tree = ast.parse(source)
        imported: set = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        violations = {
            path
            for path in imported
            if path == "ai_engine.providers"
            or path.startswith("ai_engine.providers.")
        }
        assert not violations, f"provider imports present: {violations}"


# =====================================================================
# Q. Disaster neutrality
# =====================================================================

class TestDisasterNeutrality:
    def test_method_has_no_disaster_specific_branching(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.validate_specification
        ).lower()
        for token in (
            "flood",
            "floodshield",
            "water",
            "hurricane",
            "earthquake",
            "tsunami",
            "sos",
            "rescue",
        ):
            assert token not in source, f"disaster token present: {token}"

    def test_context_adapter_has_no_disaster_specific_branching(self):
        source = inspect.getsource(to_validation_context).lower()
        for token in ("flood", "floodshield", "water", "earthquake", "disaster_type"):
            assert token not in source, f"disaster token present: {token}"

    def test_module_has_disaster_agnostic_imports(self):
        source = inspect.getsource(_orchestrator_module()).lower()
        for token in ("flood", "floodshield", "water"):
            assert token not in source, f"disaster token present: {token}"


# =====================================================================
# Earlier-boundary preservation (5.6A/5.6C contracts)
# =====================================================================

class TestEarlierBoundariesPreserved:
    @pytest.mark.asyncio
    async def test_orchestrate_context_failure_propagates_safely(self):
        """A CONTEXT-stage failure propagates; the lifecycle never runs."""
        orchestrator = _make_orchestrator()
        with patch.object(
            GenerationContextService,
            "assemble",
            new=AsyncMock(
                side_effect=GenerationProjectNotFoundError("project missing")
            ),
        ) as assemble_mock, patch.object(
            ApplicationGenerationOrchestrator,
            "scaffold_generation",
            new=AsyncMock(),
        ) as scaffold_mock:
            with pytest.raises(GenerationProjectNotFoundError):
                await orchestrator.orchestrate(
                    object(), request=_valid_request(), engine=object()
                )
            assemble_mock.assert_awaited_once()
            scaffold_mock.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_validation_requires_in_memory_contracts(self):
        validator = _RecordingValidator()
        orchestrator = _make_orchestrator(validator=validator)
        spec = _canonical_specification()
        await orchestrator.validate_specification(spec, _valid_context())
        received_spec, received_context = validator.received[0]
        assert isinstance(received_spec, GenerationSpecification)
        assert isinstance(received_context, ValidationContext)


# =====================================================================
# Alembic head integrity (no migration for 5.6D)
# =====================================================================

class TestAlembicHeadIntegrity:
    def test_no_new_alembic_head(self):
        versions_dir = (
            Path(__file__).resolve().parent.parent / "alembic" / "versions"
        )
        revisions: Dict[str, Optional[str]] = {}
        for path in versions_dir.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            rev_m = re.search(
                r"revision[^\n]*=\s*['\"]([^'\"]+)['\"]", text
            )
            if not rev_m:
                continue
            rev = rev_m.group(1)
            down_m = re.search(
                r"down_revision[^\n]*=\s*(?:['\"]([^'\"]+)['\"]|None)",
                text,
            )
            down = down_m.group(1) if (down_m and down_m.group(1)) else None
            revisions[rev] = down

        parents = {down for down in revisions.values() if down}
        assert parents.issubset(revisions), (
            "alembic graph references an unknown parent revision"
        )
        heads = set(revisions) - parents
        assert len(heads) == 1
        assert heads == {"7a3e5b91c2d4"}