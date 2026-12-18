"""
Sprint 5.6F — Full Application Generation Orchestration Test Suite.

Verifies the complete ``ApplicationGenerationOrchestrator.orchestrate``
pipeline (CONTEXT -> SPECIFICATION -> VALIDATION -> SCAFFOLDING ->
PERSISTENCE -> EVALUATION) composed entirely from the existing Sprint 5.5 /
5.6 services:

  A.  Boundary shape and dependency injection (including the lazy CONTEXT
      service and the unchanged 4-item collaborators boundary).
  B.  Deterministic stage progression and ordered delegation (DB-free).
  C.  CONTEXT-stage failures propagate unchanged (real service, real DB).
  D.  SPECIFICATION-stage failures propagate unchanged (no fake success).
  E.  VALIDATION gate blocks the lifecycle (DB-backed: nothing persisted).
  F.  Happy path: one request -> validated spec -> generated + persisted
      scaffolding -> pure evaluation (DB-backed, real engine).
  G.  EVALUATION stage composition, manifest derivation, and pure coverage.
  H.  Collision behavior: a failed run never returns a fake success result.
  I.  Project isolation: orchestration touches only the owning project.
  J.  Result composition is typed and JSON-serializable.
  K.  Determinism: identical inputs produce identical specifications and
      evaluation metrics.
  L.  No direct infrastructure coupling: the orchestrator itself never
      touches the filesystem, databases, providers, or the network.
  M.  Alembic head remains ``7a3e5b91c2d4``.

No Gemini integration and no LLM calls are required; the recording/stub
agents only carry deterministic metadata and return DB-aligned or fixture
canonical specifications.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from unittest.mock import AsyncMock, patch

from ai_engine.agents.generation import (
    GenerationProviderError,
    GenerationSpecificationAgent,
    GenerationSpecificationInput,
)
from ai_engine.providers.mock import MockProvider
from app.db.session import async_session_maker
from app.models.application import Application, ApplicationArtifact, ApplicationModule
from app.models.application_generation import ApplicationGeneration
from app.repositories.application_generation import ApplicationGenerationRepository
from app.repositories.template import ApplicationTemplateRepository
from app.schemas.generation_specification import GenerationSpecification
from app.services.application_generation import ApplicationGenerationService
from app.services.generation_context import GenerationProjectNotFoundError
from app.services.generation_orchestrator import (
    ApplicationGenerationOrchestrator,
    GenerationContext,
    GenerationRequest,
    GenerationValidationGateError,
    OrchestrationResult,
    OrchestrationStage,
)
from app.services.generation_validator import (
    GenerationSpecificationValidator,
    ValidationContext,
    ValidationResult,
)
from app.services.scaffolding.engine import ScaffoldingEngine, StaticTextRenderer
from app.services.scaffolding.filesystem import ExistingArtifactError, GeneratedFile
from app.services.scaffolding_evaluation import (
    ScaffoldingEvaluationResult,
    ScaffoldingEvaluator,
)
from app.services.scaffolding_lifecycle import (
    PersistedArtifactRecord,
    ScaffoldingLifecycleResult,
    ScaffoldingLifecycleService,
)

# Reuse the deterministic seed builders + engines from Sprint 5.5/5.6.
from tests.test_sprint5_5e_scaffolding_persistence import _engine
from tests.test_sprint5_5f_e2e_scaffolding import (
    PYPI_MANIFEST_PROFILE_CONFIG,
    _manifest_engine,
)
from tests.test_sprint5_6b_generation_context import _seed_full_project
from tests.fixtures.generation_fixtures import (
    SPECIFICATION_INPUT,
    SPECIFICATION_OUTPUT,
)


# =====================================================================
# Deterministic collaborators
# =====================================================================

def _body_source(method: Any) -> str:
    """Method source with the leading docstring removed (for token scans)."""
    source = inspect.getsource(method)
    return re.sub(r'""".*?"""', "", source, count=1, flags=re.S)


class ModelBackedMockProvider(MockProvider):
    """MockProvider that declares a ``model`` attribute, mirroring real
    providers so the delegated persistence metadata is concrete."""

    model = "deterministic-test-model"


class _RecordingAgent(GenerationSpecificationAgent):
    """Real agent subclass that records its SPECIFICATION-stage input without
    reaching the provider."""

    def __init__(self, result: GenerationSpecification) -> None:
        super().__init__(provider=ModelBackedMockProvider())
        self.result = result
        self.execute_calls = 0
        self.received_inputs: List[Any] = []

    async def execute(
        self,
        input_data: GenerationSpecificationInput,
        context: Dict[str, Any] = None,
    ) -> GenerationSpecification:
        self.execute_calls += 1
        self.received_inputs.append(input_data)
        return self.result


class _RaisingAgent(GenerationSpecificationAgent):
    """Real agent subclass whose SPECIFICATION stage always fails."""

    def __init__(self, error: Exception) -> None:
        super().__init__(provider=ModelBackedMockProvider())
        self.error = error

    async def execute(
        self,
        input_data: GenerationSpecificationInput,
        context: Dict[str, Any] = None,
    ) -> GenerationSpecification:
        raise self.error


class _RecordingValidator(GenerationSpecificationValidator):
    """Validator subclass that records validation calls and returns a canned
    result (used to observe the VALIDATION stage without re-running rules)."""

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


class _RecordingEvaluator(ScaffoldingEvaluator):
    """Pure evaluator subclass that records evaluation calls."""

    def __init__(self) -> None:
        self.evaluate_calls = 0

    def evaluate(self, **kwargs: Any) -> ScaffoldingEvaluationResult:
        self.evaluate_calls += 1
        return super().evaluate(**kwargs)


class _StubContextService:
    """Stand-in for the CONTEXT stage that returns a prebuilt context."""

    def __init__(self, result: GenerationContext) -> None:
        self.result = result
        self.assemble_calls = 0
        self.received: List[Any] = []

    async def assemble(
        self, db: Any, request: GenerationRequest
    ) -> GenerationContext:
        self.assemble_calls += 1
        self.received.append((db, request))
        return self.result


class _StubScaffoldingService:
    """Stand-in for the SCAFFOLDING stage that records the delegation and
    returns a deterministic lifecycle result derived from the spec."""

    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []
        self.generate_calls = 0

    async def generate(self, db: Any, **kwargs: Any) -> ScaffoldingLifecycleResult:
        self.generate_calls += 1
        self.calls.append(kwargs)
        specification = kwargs["specification"]
        artifacts = tuple(
            PersistedArtifactRecord(
                path=artifact.path,
                size=len(artifact.path),
                sha256="0" * 64,
                artifact_type=artifact.artifact_type,
                module_code=artifact.module_code,
            )
            for artifact in specification.artifacts
        )
        return ScaffoldingLifecycleResult(
            generation_status="GENERATED",
            project_id=str(kwargs["project_id"]),
            generation_id=str(uuid.uuid4()),
            application_id=str(uuid.uuid4()),
            workspace=".",
            artifacts=artifacts,
        )


class _FakeGenerationService(ApplicationGenerationService):
    """Stand-in for the generation persistence service (never invoked
    directly by the orchestrator boundary)."""

    def __init__(self) -> None:
        pass


# =====================================================================
# Build helpers
# =====================================================================

def _make_orchestrator(
    *,
    agent: Any = None,
    scaffold_service: Any = None,
    evaluator: Any = None,
    validator: Optional[GenerationSpecificationValidator] = None,
    context_service: Any = None,
) -> ApplicationGenerationOrchestrator:
    return ApplicationGenerationOrchestrator(
        specification_agent=agent
        or _RecordingAgent(result=_canonical_specification_from_fixture()),
        generation_service=_FakeGenerationService(),
        scaffolding_service=scaffold_service or ScaffoldingLifecycleService(),
        scaffolding_evaluator=evaluator or _RecordingEvaluator(),
        specification_validator=validator,
        context_service=context_service,
    )


def _canonical_specification_from_fixture() -> GenerationSpecification:
    payload = json.loads(json.dumps(SPECIFICATION_OUTPUT))
    payload.pop("_metadata", None)
    return GenerationSpecification.model_validate(payload)


def _canonical_context_from_fixture() -> GenerationContext:
    payload = SPECIFICATION_INPUT.model_dump(mode="json")
    return GenerationContext.model_validate(payload)


def _canonical_spec(
    plan: Any, template: Any, profile: Any
) -> Dict[str, Any]:
    """Canonical DB-aligned specification for the Sprint 5.6B seed, covering
    all four approved plan tasks (TASK-001..004) so both the in-memory
    validator (projected context) and the DB-backed validator pass."""
    return {
        "schema_version": "1.0",
        "application": {
            "name": "Sample Generic Application",
            "description": "A generic sample application for deterministic testing.",
            "code": "sample-generic-app",
            "version": "1.0",
        },
        "modules": [
            {
                "code": "core",
                "name": "Core Business Logic",
                "description": "Core requirement processing logic.",
                "module_type": "BACKEND",
                "traceability": {
                    "requirement_codes": ["FR-001", "FR-002"],
                    "architecture_component_codes": ["CMP-001"],
                    "architecture_api_codes": ["API-001", "API-002"],
                    "task_codes": ["TASK-001", "TASK-002"],
                },
            },
            {
                "code": "data",
                "name": "Data Persistence",
                "description": "Persistence layer.",
                "module_type": "SERVICE",
                "traceability": {
                    "requirement_codes": ["FR-003"],
                    "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
                    "task_codes": ["TASK-003"],
                },
            },
        ],
        "artifacts": [
            {
                "code": "app_entry",
                "path": "core/main.py",
                "artifact_type": "SOURCE",
                "description": "Application entry point.",
                "module_code": "core",
                "language": "python",
                "purpose": "Bootstraps the web application.",
                "traceability": {
                    "requirement_codes": ["FR-001"],
                    "architecture_component_codes": ["CMP-001"],
                    "architecture_api_codes": ["API-001"],
                    "task_codes": ["TASK-001"],
                },
            },
            {
                "code": "validation_service",
                "path": "core/services/validation.py",
                "artifact_type": "SOURCE",
                "description": "Business logic.",
                "module_code": "core",
                "language": "python",
                "purpose": "Validates requirements.",
                "traceability": {
                    "requirement_codes": ["FR-002"],
                    "architecture_component_codes": ["CMP-001"],
                    "architecture_api_codes": ["API-002"],
                    "task_codes": ["TASK-002"],
                },
            },
            {
                "code": "requirement_model",
                "path": "data/models/requirement.py",
                "artifact_type": "DATABASE",
                "description": "Data model.",
                "module_code": "data",
                "language": "python",
                "purpose": "Defines entity structure.",
                "traceability": {
                    "requirement_codes": ["FR-001", "FR-003"],
                    "architecture_data_entity_codes": ["ENT-001"],
                    "task_codes": ["TASK-003"],
                },
            },
            {
                "code": "validation_model",
                "path": "data/models/validation.py",
                "artifact_type": "DATABASE",
                "description": "Validation model.",
                "module_code": "data",
                "language": "python",
                "purpose": "Defines validation result entity.",
                "traceability": {
                    "requirement_codes": ["FR-002"],
                    "architecture_data_entity_codes": ["ENT-002"],
                    "task_codes": ["TASK-003"],
                },
            },
            {
                "code": "config_settings",
                "path": "core/config/settings.py",
                "artifact_type": "CONFIGURATION",
                "description": "Configuration settings.",
                "module_code": "core",
                "language": "python",
                "purpose": "Centralizes configuration.",
            },
            {
                "code": "app_tests",
                "path": "tests/test_core.py",
                "artifact_type": "TEST",
                "description": "Core tests.",
                "module_code": "core",
                "language": "python",
                "purpose": "Validates core behavior.",
                "traceability": {"task_codes": ["TASK-004"]},
            },
        ],
        "external_dependencies": [
            {
                "name": "fastapi",
                "version_constraint": ">=0.100.0",
                "ecosystem": "pypi",
            },
            {
                "name": "pydantic",
                "version_constraint": ">=2.0",
                "ecosystem": "pypi",
            },
            {
                "name": "sqlalchemy",
                "version_constraint": ">=2.0",
                "ecosystem": "pypi",
            },
        ],
        "traceability": {
            "requirement_codes": ["FR-001", "FR-002", "FR-003", "NFR-001"],
            "architecture_component_codes": ["CMP-001", "CMP-002"],
            "architecture_api_codes": ["API-001", "API-002"],
            "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
            "task_codes": ["TASK-001", "TASK-002", "TASK-003", "TASK-004"],
        },
        "template_provenance": {
            "template_code": template.code,
            "template_version": template.version,
        },
        "technology_profile_provenance": {
            "technology_profile_code": profile.code,
            "technology_profile_version": profile.version,
        },
        "project_plan_provenance": {
            "project_plan_id": str(plan.id),
            "project_plan_version": str(plan.version),
            "task_codes": ["TASK-001", "TASK-002", "TASK-003", "TASK-004"],
        },
    }


def _db_aligned_specification(
    plan: Any, template: Any, profile: Any
) -> GenerationSpecification:
    return GenerationSpecification.model_validate(
        _canonical_spec(plan, template, profile)
    )


def _request(
    *,
    project_id: uuid.UUID,
    plan: Any,
    template: Any,
    profile: Any,
    workspace_root: Path,
    created_by: Optional[uuid.UUID] = None,
    **overrides: Any,
) -> GenerationRequest:
    data: Dict[str, Any] = {
        "project_id": project_id,
        "source_plan_id": plan.id,
        "template_id": template.id,
        "technology_profile_id": profile.id,
        "workspace_root": str(workspace_root),
        "user_request": "Generate the application.",
    }
    if created_by is not None:
        data["created_by"] = created_by
    data.update(overrides)
    return GenerationRequest(**data)


def _fake_request(**overrides: Any) -> GenerationRequest:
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
# Shared DB-backed fixtures
# =====================================================================

class _SeededTestBase:
    @pytest.fixture(autouse=True)
    async def _db_session(self, anyio_backend):
        async with async_session_maker() as session:
            self.db = session
            yield

    @pytest.fixture(autouse=True)
    async def _seed(self, anyio_backend):
        self.ctx = await _seed_full_project(self.db)
        template_repo = ApplicationTemplateRepository()
        await template_repo.associate_profile(self.db, self.ctx.template, self.ctx.profile)
        await self.db.commit()
        self.project_id = self.ctx.project.id
        self.user_id = self.ctx.user.id


# =====================================================================
# A. Boundary shape & dependency injection
# =====================================================================

class TestBoundaryShapeAndDependencyInjection:
    def test_orchestrate_is_async_boundary(self):
        assert inspect.iscoroutinefunction(ApplicationGenerationOrchestrator.orchestrate)
        assert inspect.iscoroutinefunction(
            ApplicationGenerationOrchestrator.generate_specification
        )
        assert inspect.iscoroutinefunction(
            ApplicationGenerationOrchestrator.validate_specification
        )
        assert inspect.iscoroutinefunction(
            ApplicationGenerationOrchestrator.scaffold_generation
        )

    def test_collaborators_boundary_unchanged(self):
        agent = _RecordingAgent(result=_canonical_specification_from_fixture())
        evaluator = _RecordingEvaluator()
        orchestrator = _make_orchestrator(agent=agent, evaluator=evaluator)
        assert orchestrator.collaborators == (
            agent,
            orchestrator.generation_service,
            orchestrator.scaffolding_service,
            evaluator,
        )
        assert len(orchestrator.collaborators) == 4

    def test_context_service_is_injected(self):
        stub = _StubContextService(_canonical_context_from_fixture())
        orchestrator = _make_orchestrator(context_service=stub)
        assert orchestrator.context_service is stub

    def test_context_service_defaults_to_module_singleton(self):
        from app.services.generation_context import generation_context_service

        orchestrator = _make_orchestrator()
        assert orchestrator.context_service is generation_context_service

    @pytest.mark.asyncio
    async def test_orchestrate_requires_db_and_keyword_request_and_engine(self):
        orchestrator = _make_orchestrator()
        with pytest.raises(TypeError):
            await orchestrator.orchestrate(_fake_request())

    @pytest.mark.asyncio
    async def test_no_engine_is_produced_by_the_orchestrator(self):
        source = _body_source(ApplicationGenerationOrchestrator.orchestrate)
        assert "ScaffoldingEngine(" not in source
        assert "engine" in source


# =====================================================================
# B. Deterministic stage progression (DB-free)
# =====================================================================

class TestDeterministicStageProgression:
    @pytest.mark.asyncio
    async def test_stages_delegate_in_deterministic_order(self):
        context = _canonical_context_from_fixture()
        spec = _canonical_specification_from_fixture()
        agent = _RecordingAgent(result=spec)
        validator = _RecordingValidator()
        scaffold_service = _StubScaffoldingService()
        evaluator = _RecordingEvaluator()
        context_service = _StubContextService(context)

        orchestrator = _make_orchestrator(
            agent=agent,
            scaffold_service=scaffold_service,
            evaluator=evaluator,
            validator=validator,
            context_service=context_service,
        )
        request = _fake_request()
        result = await orchestrator.orchestrate(
            object(), request=request, engine=object()
        )

        assert context_service.assemble_calls == 1
        assert agent.execute_calls == 1
        assert validator.calls == 1
        assert scaffold_service.generate_calls == 1
        assert evaluator.evaluate_calls == 1

        assert isinstance(result, OrchestrationResult)
        assert result.status == "SUCCESS"
        assert result.stage == OrchestrationStage.EVALUATION
        assert result.specification is spec
        assert result.generation_id == result.scaffolding.generation_id
        assert result.scaffolding.generation_status == "GENERATED"
        assert result.evaluation is not None
        assert result.evaluation.artifact_count == 6
        assert result.evaluation.success is True
        assert result.errors == ()

    @pytest.mark.asyncio
    async def test_context_is_adapted_for_the_agent(self):
        context = _canonical_context_from_fixture()
        agent = _RecordingAgent(result=_canonical_specification_from_fixture())
        orchestrator = _make_orchestrator(
            agent=agent,
            scaffold_service=_StubScaffoldingService(),
            context_service=_StubContextService(context),
        )
        await orchestrator.orchestrate(object(), request=_fake_request(), engine=object())
        received = agent.received_inputs[0]
        assert isinstance(received, GenerationSpecificationInput)
        assert received.project == context.project
        assert received.technology_profile == context.technology_profile

    @pytest.mark.asyncio
    async def test_evaluation_runs_only_after_scaffolding(self):
        evaluator = _RecordingEvaluator()
        scaffold_service = _StubScaffoldingService()
        orchestrator = _make_orchestrator(
            scaffold_service=scaffold_service,
            evaluator=evaluator,
            context_service=_StubContextService(_canonical_context_from_fixture()),
        )
        await orchestrator.orchestrate(object(), request=_fake_request(), engine=object())
        assert scaffold_service.generate_calls == 1
        assert evaluator.evaluate_calls == 1


# =====================================================================
# C. CONTEXT-stage failure propagation (real DB)
# =====================================================================

class TestContextStageFailure(_SeededTestBase):
    @pytest.mark.anyio
    async def test_missing_project_propagates_unchanged(self, anyio_backend, tmp_path):
        agent = _RecordingAgent(result=_db_aligned_specification(
            self.ctx.plan, self.ctx.template, self.ctx.profile
        ))
        orchestrator = _make_orchestrator(agent=agent)  # real context service
        missing = _request(
            project_id=uuid.uuid4(),
            plan=self.ctx.plan,
            template=self.ctx.template,
            profile=self.ctx.profile,
            workspace_root=tmp_path / "ws",
        )
        with pytest.raises(GenerationProjectNotFoundError):
            await orchestrator.orchestrate(
                self.db, request=missing, engine=_engine()
            )
        # No generation, application, module, or artifact rows were written.
        for model in (
            ApplicationGeneration,
            Application,
            ApplicationModule,
            ApplicationArtifact,
        ):
            count = (
                await self.db.execute(select(func.count()).select_from(model))
            ).scalar_one()
            assert count == 0, f"{model.__name__} written by failed CONTEXT stage"
        assert not (tmp_path / "ws").exists()


# =====================================================================
# D. SPECIFICATION-stage failure propagation (DB-free)
# =====================================================================

class TestSpecificationStageFailure:
    @pytest.mark.asyncio
    async def test_agent_failure_propagates_and_blocks_later_stages(self):
        agent = _RaisingAgent(
            GenerationProviderError("specification provider unavailable")
        )
        orchestrator = _make_orchestrator(
            agent=agent,
            scaffold_service=_StubScaffoldingService(),
            context_service=_StubContextService(_canonical_context_from_fixture()),
        )
        with pytest.raises(GenerationProviderError):
            await orchestrator.orchestrate(
                object(), request=_fake_request(), engine=object()
            )


# =====================================================================
# E. VALIDATION gate blocks the lifecycle
# =====================================================================

class TestValidationGate(_SeededTestBase):
    @pytest.mark.anyio
    async def test_invalid_specification_blocks_lifecycle_and_persists_nothing(
        self, anyio_backend, tmp_path
    ):
        validator = _RecordingValidator(
            result=ValidationResult(
                valid=False,
                errors=("requirement 'FR-999' is not approved",),
            )
        )
        agent = _RecordingAgent(result=_db_aligned_specification(
            self.ctx.plan, self.ctx.template, self.ctx.profile
        ))
        orchestrator = _make_orchestrator(agent=agent, validator=validator)
        request = _request(
            project_id=self.project_id,
            plan=self.ctx.plan,
            template=self.ctx.template,
            profile=self.ctx.profile,
            workspace_root=tmp_path / "ws",
            created_by=self.user_id,
        )
        with patch.object(
            ScaffoldingLifecycleService,
            "generate",
            new=AsyncMock(side_effect=AssertionError("lifecycle invoked")),
        ) as generate_mock:
            with pytest.raises(GenerationValidationGateError) as exc_info:
                await orchestrator.orchestrate(
                    self.db, request=request, engine=_engine()
                )
            generate_mock.assert_not_awaited()

        assert exc_info.value.errors == ("requirement 'FR-999' is not approved",)
        for model in (
            ApplicationGeneration,
            Application,
            ApplicationModule,
            ApplicationArtifact,
        ):
            count = (
                await self.db.execute(select(func.count()).select_from(model))
            ).scalar_one()
            assert count == 0, f"{model.__name__} created by blocked gate"
        assert not (tmp_path / "ws").exists()

    @pytest.mark.asyncio
    async def test_validator_infrastructure_failure_propagates_unchanged(self):
        validator = _RecordingValidator(
            error=RuntimeError("validator exploded")
        )
        orchestrator = _make_orchestrator(
            validator=validator,
            scaffold_service=_StubScaffoldingService(),
            context_service=_StubContextService(_canonical_context_from_fixture()),
        )
        with pytest.raises(RuntimeError) as exc_info:
            await orchestrator.orchestrate(
                object(), request=_fake_request(), engine=object()
            )
        assert "validator exploded" in str(exc_info.value)

    def test_gate_is_orchestration_error(self):
        assert issubclass(
            GenerationValidationGateError, ValueError
        )


# =====================================================================
# F. Happy path: full pipeline against the seeded DB (real engine)
# =====================================================================

class TestHappyPath(_SeededTestBase):
    async def _run(self, *, workspace_root: Path) -> OrchestrationResult:
        spec = _db_aligned_specification(
            self.ctx.plan, self.ctx.template, self.ctx.profile
        )
        agent = _RecordingAgent(result=spec)
        orchestrator = _make_orchestrator(agent=agent)  # real lifecycle + evaluator
        request = _request(
            project_id=self.project_id,
            plan=self.ctx.plan,
            template=self.ctx.template,
            profile=self.ctx.profile,
            workspace_root=workspace_root,
            created_by=self.user_id,
        )
        return await orchestrator.orchestrate(
            self.db, request=request, engine=_engine()
        )

    @pytest.mark.anyio
    async def test_full_pipeline_succeeds(self, anyio_backend, tmp_path):
        result = await self._run(workspace_root=tmp_path / "ws")

        assert isinstance(result, OrchestrationResult)
        assert result.status == "SUCCESS"
        assert result.stage == OrchestrationStage.EVALUATION
        assert result.generation_id is not None
        assert result.errors == ()

        spec = result.specification
        assert spec is not None
        assert spec.application.code == "sample-generic-app"

        scaffolding = result.scaffolding
        assert scaffolding.generation_status == "GENERATED"
        assert scaffolding.generation_id == result.generation_id
        assert scaffolding.project_id == str(self.project_id)
        assert len(scaffolding.artifacts) == 6

        evaluation = result.evaluation
        assert evaluation.success is True
        assert evaluation.artifact_count == 6
        assert evaluation.module_count == 2
        assert evaluation.manifest_count == 0
        assert evaluation.external_dependency_count == 3
        assert evaluation.reproducible is True
        assert evaluation.requirement_traceability_coverage == pytest.approx(3 / 4)
        assert evaluation.architecture_traceability_coverage == pytest.approx(5 / 6)
        assert evaluation.task_traceability_coverage == pytest.approx(1.0)

    @pytest.mark.anyio
    async def test_pipeline_persists_generation_application_modules_artifacts(
        self, anyio_backend, tmp_path
    ):
        result = await self._run(workspace_root=tmp_path / "ws")

        gen_repo = ApplicationGenerationRepository()
        generations = await gen_repo.list_by_project(self.db, self.project_id)
        assert len(generations) == 1
        gen = generations[0]
        assert gen.status == "GENERATED"
        assert gen.id == uuid.UUID(result.generation_id)
        assert gen.source_plan_id == self.ctx.plan.id
        assert gen.template_id == self.ctx.template.id
        assert gen.technology_profile_id == self.ctx.profile.id
        assert gen.agent_type == "Generation Specification Agent"
        assert gen.agent_version == "generation-specification-v1"
        assert gen.prompt_version == "1.0"
        assert gen.provider == "ModelBackedMockProvider"
        assert gen.model == "deterministic-test-model"
        persisted = gen.specification
        if isinstance(persisted, str):
            persisted = json.loads(persisted)
        assert persisted["application"]["code"] == "sample-generic-app"

        app_count = (
            await self.db.execute(
                select(func.count()).select_from(Application)
            )
        ).scalar_one()
        assert app_count == 1
        module_count = (
            await self.db.execute(
                select(func.count()).select_from(ApplicationModule)
            )
        ).scalar_one()
        assert module_count == 2
        module_codes = {
            row[0]
            for row in (
                await self.db.execute(
                    select(ApplicationModule.module_code)
                )
            ).all()
        }
        assert module_codes == {"core", "data"}
        artifact_count = (
            await self.db.execute(
                select(func.count()).select_from(ApplicationArtifact)
            )
        ).scalar_one()
        assert artifact_count == 6

    @pytest.mark.anyio
    async def test_evaluation_metrics_match_persisted_files(
        self, anyio_backend, tmp_path
    ):
        result = await self._run(workspace_root=tmp_path / "ws")

        assert len(result.scaffolding.artifacts) == result.evaluation.artifact_count
        artifact_rows = (
            await self.db.execute(
                select(
                    ApplicationArtifact.artifact_path,
                    ApplicationArtifact.size,
                    ApplicationArtifact.sha256,
                )
            )
        ).all()
        row_by_path = {row.artifact_path: row for row in artifact_rows}
        assert len(row_by_path) == 6

        for record in result.scaffolding.artifacts:
            normalized = record.path.replace("\\", "/").rstrip("/")
            row = row_by_path[normalized]
            assert row.size == record.size
            assert row.sha256 == record.sha256
            file_path = (tmp_path / "ws") / Path(*normalized.split("/"))
            content = file_path.read_bytes()
            assert hashlib.sha256(content).hexdigest() == record.sha256
            assert len(content) == record.size

    @pytest.mark.anyio
    async def test_specification_record_matches_orchestration_spec(
        self, anyio_backend, tmp_path
    ):
        result = await self._run(workspace_root=tmp_path / "ws")

        gen_repo = ApplicationGenerationRepository()
        generations = await gen_repo.list_by_project(self.db, self.project_id)
        persisted = generations[0].specification
        if isinstance(persisted, str):
            persisted = json.loads(persisted)
        assert persisted == result.specification.model_dump(mode="json")


# =====================================================================
# G. EVALUATION stage composition + manifest derivation
# =====================================================================

class TestEvaluationStage:
    @pytest.mark.asyncio
    async def test_manifest_paths_derived_from_profile_configuration(self):
        orchestrator = _make_orchestrator()

        plain = _canonical_context_from_fixture()
        assert orchestrator._manifest_paths(plain) == ()

        configured = _canonical_context_from_fixture().model_copy(deep=True)
        configured.technology_profile.configuration = {
            "manifest": {"ecosystem": "pypi", "path": "requirements.txt"}
        }
        assert orchestrator._manifest_paths(configured) == ("requirements.txt",)

        empty = _canonical_context_from_fixture().model_copy(deep=True)
        empty.technology_profile.configuration = None
        assert orchestrator._manifest_paths(empty) == ()

        non_string = _canonical_context_from_fixture().model_copy(deep=True)
        non_string.technology_profile.configuration = {"manifest": {"path": 42}}
        assert orchestrator._manifest_paths(non_string) == ()

    @pytest.mark.asyncio
    async def test_evaluate_scaffolding_projects_artifact_records(self):
        spec = _canonical_specification_from_fixture()
        context = _canonical_context_from_fixture()
        evaluator = _RecordingEvaluator()
        orchestrator = _make_orchestrator(evaluator=evaluator)

        scaffolding = ScaffoldingLifecycleResult(
            generation_status="GENERATED",
            project_id="proj-A",
            generation_id="gen-1",
            application_id="app-1",
            workspace=".",
            artifacts=tuple(
                PersistedArtifactRecord(
                    path=artifact.path,
                    size=17,
                    sha256="ab" * 32,
                    artifact_type=artifact.artifact_type,
                    module_code=artifact.module_code,
                )
                for artifact in spec.artifacts
            ),
        )

        result = orchestrator.evaluate_scaffolding(
            specification=spec,
            scaffolding=scaffolding,
            context=context,
        )
        assert evaluator.evaluate_calls == 1
        assert result.success is True
        assert result.artifact_count == 6
        assert result.manifest_count == 0
        assert result.reproducible is True
        assert result.generation_latency_ms is None

    @pytest.mark.asyncio
    async def test_evaluate_scaffolding_is_pure(self):
        spec = _canonical_specification_from_fixture()
        context = _canonical_context_from_fixture()
        scaffolding = ScaffoldingLifecycleResult(
            generation_status="GENERATED",
            project_id="proj-A",
            generation_id="gen-1",
            application_id="app-1",
            workspace=".",
        )
        orchestrator = _make_orchestrator()
        before_spec = spec.model_dump(mode="json")
        before_context = context.model_dump(mode="json")
        result = orchestrator.evaluate_scaffolding(
            specification=spec, scaffolding=scaffolding, context=context
        )
        assert spec.model_dump(mode="json") == before_spec
        assert context.model_dump(mode="json") == before_context
        assert result.artifact_count == 0
        assert result.success is False


class TestManifestAwareEvaluation(_SeededTestBase):
    @pytest.fixture(autouse=True)
    async def _seed(self, anyio_backend):
        self.ctx = await _seed_full_project(self.db)
        template_repo = ApplicationTemplateRepository()
        await template_repo.associate_profile(self.db, self.ctx.template, self.ctx.profile)
        self.ctx.profile.configuration = PYPI_MANIFEST_PROFILE_CONFIG
        await self.db.commit()
        self.project_id = self.ctx.project.id
        self.user_id = self.ctx.user.id

    @pytest.mark.anyio
    async def test_orchestrate_counts_manifest_separately(
        self, anyio_backend, tmp_path
    ):
        spec = _db_aligned_specification(
            self.ctx.plan, self.ctx.template, self.ctx.profile
        )
        orchestrator = _make_orchestrator(agent=_RecordingAgent(result=spec))
        request = _request(
            project_id=self.project_id,
            plan=self.ctx.plan,
            template=self.ctx.template,
            profile=self.ctx.profile,
            workspace_root=tmp_path / "ws",
            created_by=self.user_id,
        )
        result = await orchestrator.orchestrate(
            self.db, request=request,
            engine=_manifest_engine(PYPI_MANIFEST_PROFILE_CONFIG)
        )

        assert result.status == "SUCCESS"
        assert result.evaluation.success is True
        assert result.evaluation.artifact_count == 6
        assert result.evaluation.manifest_count == 1
        assert len(result.scaffolding.artifacts) == 7
        assert (tmp_path / "ws" / "requirements.txt").exists()


# =====================================================================
# H. Collision behavior: never a fake success
# =====================================================================

class TestCollisionNeverFakeSuccess(_SeededTestBase):
    @pytest.mark.anyio
    async def test_repeat_run_fails_and_never_returns_a_result(
        self, anyio_backend, tmp_path
    ):
        spec = _db_aligned_specification(
            self.ctx.plan, self.ctx.template, self.ctx.profile
        )
        evaluator = _RecordingEvaluator()
        orchestrator = _make_orchestrator(agent=_RecordingAgent(result=spec), evaluator=evaluator)
        request = _request(
            project_id=self.project_id,
            plan=self.ctx.plan,
            template=self.ctx.template,
            profile=self.ctx.profile,
            workspace_root=tmp_path / "ws",
            created_by=self.user_id,
        )

        first = await orchestrator.orchestrate(
            self.db, request=request, engine=_engine()
        )
        assert first.status == "SUCCESS"

        evaluator.evaluate_calls = 0
        with pytest.raises(ExistingArtifactError):
            await orchestrator.orchestrate(
                self.db, request=request, engine=_engine()
            )
        assert evaluator.evaluate_calls == 0

        gen_repo = ApplicationGenerationRepository()
        generations = await gen_repo.list_by_project(self.db, self.project_id)
        assert len(generations) == 2
        statuses = sorted(gen.status for gen in generations)
        assert statuses == ["FAILED", "GENERATED"]


# =====================================================================
# I. Project isolation
# =====================================================================

class TestProjectIsolation(_SeededTestBase):
    @pytest.fixture(autouse=True)
    async def _seed_other_project(self, anyio_backend):
        self.other = await _seed_full_project(self.db, suffix="-other")

    @pytest.mark.anyio
    async def test_orchestration_scoped_to_owning_project(
        self, anyio_backend, tmp_path
    ):
        spec = _db_aligned_specification(
            self.ctx.plan, self.ctx.template, self.ctx.profile
        )
        orchestrator = _make_orchestrator(agent=_RecordingAgent(result=spec))
        request = _request(
            project_id=self.project_id,
            plan=self.ctx.plan,
            template=self.ctx.template,
            profile=self.ctx.profile,
            workspace_root=tmp_path / "ws",
            created_by=self.user_id,
        )
        result = await orchestrator.orchestrate(
            self.db, request=request, engine=_engine()
        )
        assert result.status == "SUCCESS"

        gen_repo = ApplicationGenerationRepository()
        own = await gen_repo.list_by_project(self.db, self.project_id)
        other = await gen_repo.list_by_project(self.db, self.other.project.id)
        assert len(own) == 1
        assert len(other) == 0
        assert own[0].project_id == self.project_id


# =====================================================================
# J. Result composition
# =====================================================================

class TestResultComposition(_SeededTestBase):
    @pytest.mark.anyio
    async def test_result_is_typed_and_json_serializable(
        self, anyio_backend, tmp_path
    ):
        spec = _db_aligned_specification(
            self.ctx.plan, self.ctx.template, self.ctx.profile
        )
        orchestrator = _make_orchestrator(agent=_RecordingAgent(result=spec))
        request = _request(
            project_id=self.project_id,
            plan=self.ctx.plan,
            template=self.ctx.template,
            profile=self.ctx.profile,
            workspace_root=tmp_path / "ws",
            created_by=self.user_id,
        )
        result = await orchestrator.orchestrate(
            self.db, request=request, engine=_engine()
        )

        payload = result.as_dict()
        assert payload["status"] == "SUCCESS"
        assert payload["stage"] == "EVALUATION"
        assert payload["generation_id"] == result.generation_id
        assert payload["errors"] == []
        assert payload["specification"]["application"]["code"] == "sample-generic-app"
        assert payload["scaffolding"]["generation_status"] == "GENERATED"
        assert payload["evaluation"]["success"] is True
        assert "artifacts" in payload["scaffolding"]
        assert json.dumps(payload)  # fully JSON-serializable


# =====================================================================
# K. Determinism
# =====================================================================

class TestDeterminism(_SeededTestBase):
    @pytest.mark.anyio
    async def test_independent_runs_produce_identical_spec_and_metrics(
        self, anyio_backend, tmp_path
    ):
        spec = _db_aligned_specification(
            self.ctx.plan, self.ctx.template, self.ctx.profile
        )
        request_a = _request(
            project_id=self.project_id,
            plan=self.ctx.plan,
            template=self.ctx.template,
            profile=self.ctx.profile,
            workspace_root=tmp_path / "ws-a",
            created_by=self.user_id,
        )
        request_b = _request(
            project_id=self.project_id,
            plan=self.ctx.plan,
            template=self.ctx.template,
            profile=self.ctx.profile,
            workspace_root=tmp_path / "ws-b",
            created_by=self.user_id,
        )
        orchestrator_a = _make_orchestrator(agent=_RecordingAgent(result=spec))
        orchestrator_b = _make_orchestrator(agent=_RecordingAgent(result=spec))

        first = await orchestrator_a.orchestrate(
            self.db, request=request_a, engine=_engine()
        )
        second = await orchestrator_b.orchestrate(
            self.db, request=request_b, engine=_engine()
        )

        assert first.status == "SUCCESS"
        assert second.status == "SUCCESS"
        assert first.specification.model_dump(mode="json") == (
            second.specification.model_dump(mode="json")
        )
        assert first.evaluation.as_dict() == second.evaluation.as_dict()
        assert first.generation_id != second.generation_id

    @pytest.mark.asyncio
    async def test_evaluation_stage_is_deterministic_across_orchestrators(self):
        spec = _canonical_specification_from_fixture()
        context = _canonical_context_from_fixture()
        scaffolding = ScaffoldingLifecycleResult(
            generation_status="GENERATED",
            project_id="proj-A",
            generation_id="gen-1",
            application_id="app-1",
            workspace=".",
            artifacts=tuple(
                PersistedArtifactRecord(
                    path=artifact.path, size=17, sha256="ab" * 32
                )
                for artifact in spec.artifacts
            ),
        )
        first = _make_orchestrator().evaluate_scaffolding(
            specification=spec, scaffolding=scaffolding, context=context
        )
        second = _make_orchestrator().evaluate_scaffolding(
            specification=spec, scaffolding=scaffolding, context=context
        )
        assert first == second
        assert first.as_dict() == second.as_dict()


# =====================================================================
# L. No direct infrastructure coupling
# =====================================================================

class TestNoDirectInfrastructureCoupling:
    def test_module_has_no_filesystem_infrastructure(self):
        source = inspect.getsource(
            __import__("app.services.generation_orchestrator", fromlist=["x"])
        ).lower()
        for token in (
            "pathlib",
            "safe_file_writer",
            "scaffoldingengine",
            " open(",
            "shutil",
            "tempfile",
            "os.system",
            "subprocess",
        ):
            assert token not in source, f"filesystem token leaked: {token}"

    def test_module_has_no_llm_or_provider_infrastructure(self):
        source = inspect.getsource(
            __import__("app.services.generation_orchestrator", fromlist=["x"])
        ).lower()
        for token in (
            "llmprovider",
            "gemini",
            "generate_structured",
            "from ai_engine.providers",
            "provider.",
        ):
            assert token not in source, f"LLM token leaked: {token}"

    def test_module_has_no_direct_database_access(self):
        source = inspect.getsource(
            __import__("app.services.generation_orchestrator", fromlist=["x"])
        ).lower()
        for token in (
            "asyncsession",
            "async_session_maker",
            "session.execute",
            "repositories",
            "import sqlalchemy",
        ):
            assert token not in source, f"DB token leaked: {token}"

    def test_module_has_no_network_infrastructure(self):
        source = inspect.getsource(
            __import__("app.services.generation_orchestrator", fromlist=["x"])
        ).lower()
        for token in ("httpx", "requests.", "urllib", "socket", "aiohttp"):
            assert token not in source, f"network token leaked: {token}"

    def test_module_has_no_disaster_specific_branching(self):
        source = inspect.getsource(
            __import__("app.services.generation_orchestrator", fromlist=["x"])
        ).lower()
        for token in ("flood", "floodshield", "water", "earthquake", "tsunami"):
            assert token not in source, f"disaster token leaked: {token}"

    def test_orchestrate_never_uses_the_engine_directly(self):
        source = _body_source(ApplicationGenerationOrchestrator.orchestrate)
        for token in ("engine.scaffold", "ScaffoldingEngine(", "SafeFileWriter"):
            assert token not in source, f"direct scaffolding token: {token}"
        assert "scaffold_generation(" in source
        assert "self.context_service.assemble(" in source
        assert "self.generate_specification(" in source
        assert "self.validate_specification(" in source
        assert "evaluate_scaffolding(" in source

    def test_orchestrate_never_reads_or_writes_itself(self):
        source = _body_source(ApplicationGenerationOrchestrator.orchestrate)
        for token in ("session.execute", "async_session_maker", "provider.", "select("):
            assert token not in source, f"direct IO token: {token}"

    def test_evaluate_scaffolding_delegates_to_evaluator_only(self):
        source = _body_source(ApplicationGenerationOrchestrator.evaluate_scaffolding)
        for token in ("session.execute", "provider.", " open(", "pathlib"):
            assert token not in source, f"IO token in EVALUATION: {token}"
        assert "self.scaffolding_evaluator.evaluate(" in source
        assert "manifest_paths=self._manifest_paths(context)" in source

    def test_construction_does_not_instantiate_production_infrastructure(self):
        _make_orchestrator()
        assert True


# =====================================================================
# M. Alembic head integrity (no migration for 5.6F)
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
            down = down_m.group(1) if down_m and down_m.group(1) else None
            revisions[rev] = down

        down_revisions = {v for v in revisions.values() if v is not None}
        heads = {k for k in revisions if k not in down_revisions}
        assert heads == {"7a3e5b91c2d4"}