"""
Sprint 5.6E — Scaffolding Integration & Persistence tests.

Verifies the SCAFFOLDING + PERSISTENCE stage of the orchestration boundary:
a verified VALIDATION-stage ``ValidationResult`` is handed through
``ApplicationGenerationOrchestrator.scaffold_generation`` to the existing
``ScaffoldingLifecycleService`` (Sprint 5.5E) so the application is scaffolded
and persisted deterministically:

    GenerationSpecification + ValidationResult(valid=True)
        -> VALIDATION gate                    (GenerationValidationGateError blocks)
        -> ScaffoldingLifecycleService.generate(...)   (delegation, no internal use)
        -> SCAFFOLDING + PERSISTENCE          (returns ScaffoldingLifecycleResult)
        -> STOP                       (no evaluation, no LLM, no extra orchestrate)

Coverage:

  A.  Dependency injection: the lifecycle service is injected, never
      reconstructed inside the stage; the boundary composes the existing
      collaborators only.
  B.  Valid gate: ``ValidationResult(valid=True)`` reaches the lifecycle and
      the generation is scaffolded + persisted (GENERATED, modules, artifacts,
      files, agent/prompt/provider/model metadata, minimal input snapshot).
  C.  Invalid gate: ``ValidationResult(valid=False, ...)`` raises
      ``GenerationValidationGateError``; no lifecycle call, no persistence,
      no workspace writes.
  D.  Absent gate: ``validation=None`` is blocked equally.
  E.  Failure propagation: lifecycle failures (``GenerationSpecificationUnacceptableError``)
      propagate unchanged with a FAILED generation recorded by the lifecycle.
  F.  Collision behavior: ``ExistingArtifactError`` propagates unchanged on a
      workspace re-run; no duplicate artifact rows.
  G.  Deterministic persistence: modules come ONLY from the specification and
      repeated runs produce identical artifact metadata with no duplicate
      applications for the same source plan.
  H.  Project isolation: artifacts are invisible to foreign project scopes.
  I.  Workspace security: the orchestrator never resolves or writes paths
      itself; all generated files land at runtime under the workspace root.
  J.  No evaluation is invoked by the SCAFFOLDING stage.
  K.  No direct scaffolding internals: the stage never uses the engine /
      writer / assembler / renderer / manifest components itself.
  L.  No direct repository persistence: the stage never calls repositories or
      commits.
  M.  No LLM / provider / agent interaction occurs during the stage.
  N.  Persistence metadata conventions: agent_type / agent_version /
      prompt_version / provider / model become policy inputs (via the
      lifecycle) and the minimal deterministic input snapshot is persisted.
  O.  Disaster neutrality: no disaster-specific branching is added; the
      ``orchestrate()`` boundary is connected end-to-end (Sprint 5.6F) and
      the Alembic head remains ``7a3e5b91c2d4``.

No Gemini integration and no LLM calls are required; the MockProvider subclass
only carries deterministic metadata.
"""
from __future__ import annotations

import hashlib
import inspect
import re
import uuid
from contextlib import ExitStack
from pathlib import Path
from typing import Any, Dict, Optional

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from unittest.mock import AsyncMock, patch

from ai_engine.agents.generation import GenerationSpecificationAgent
from ai_engine.providers.mock import MockProvider
from app.db.session import async_session_maker
from app.models.application import Application, ApplicationArtifact, ApplicationModule
from app.models.application_generation import ApplicationGeneration
from app.repositories.application import ApplicationRepository
from app.repositories.application_generation import ApplicationGenerationRepository
from app.schemas.generation_specification import GenerationSpecification
from app.services.application_generation import ApplicationGenerationService
from app.services.generation_context import (
    GenerationContextService,
    GenerationProjectNotFoundError,
)
from app.services.generation_orchestrator import (
    ApplicationGenerationOrchestrator,
    GenerationOrchestrationError,
    GenerationRequest,
    GenerationValidationGateError,
    OrchestrationStage,
)
from app.services.generation_validator import ValidationResult
from app.services.scaffolding.engine import ScaffoldingEngine, StaticTextRenderer
from app.services.scaffolding.filesystem import ExistingArtifactError
from app.services.scaffolding_evaluation import (
    ScaffoldingEvaluationResult,
    ScaffoldingEvaluator,
)
from app.services.scaffolding_lifecycle import (
    GenerationSpecificationUnacceptableError,
    ScaffoldingLifecycleResult,
    ScaffoldingLifecycleService,
)

# Reuse the deterministic seed builders + engine from Sprint 5.5E.
from tests.test_sprint5_5e_scaffolding_persistence import (
    _canonical_spec,
    _engine,
    _seed_full,
)


# =====================================================================
# Deterministic metadata collaborators
# =====================================================================

def _body_source(method: Any) -> str:
    """Method source with the leading docstring removed (for token scans)."""
    source = inspect.getsource(method)
    return re.sub(r'""".*?"""', "", source, count=1, flags=re.S)


class ModelBackedMockProvider(MockProvider):
    """MockProvider that declares a ``model`` attribute, mirroring real
    providers (e.g. GeminiProvider) so the delegated metadata is concrete."""

    model = "deterministic-test-model"


def _specification_agent() -> GenerationSpecificationAgent:
    return GenerationSpecificationAgent(provider=ModelBackedMockProvider())


class _FakeGenerationService:
    """Stand-in for the generation persistence service (never invoked directly
    by the SCAFFOLDING stage; the lifecycle owns its own service)."""


class _FakeScaffoldingEvaluator(ScaffoldingEvaluator):
    """Stand-in for the pure scaffolding evaluator (never invoked)."""


class _RecordingScaffoldingService(ScaffoldingLifecycleService):
    """Real lifecycle service that records the delegation kwargs."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[Dict[str, Any]] = []

    async def generate(self, db: AsyncSession, **kwargs: Any) -> ScaffoldingLifecycleResult:
        self.calls.append(kwargs)
        return await super().generate(db, **kwargs)


def _make_orchestrator(
    *,
    agent: Any = None,
    gen_service: Any = None,
    scaffold_service: Any = None,
    evaluator: Any = None,
) -> ApplicationGenerationOrchestrator:
    return ApplicationGenerationOrchestrator(
        specification_agent=agent or _specification_agent(),
        generation_service=gen_service or _FakeGenerationService(),
        scaffolding_service=scaffold_service or ScaffoldingLifecycleService(),
        scaffolding_evaluator=evaluator or _FakeScaffoldingEvaluator(),
    )


# =====================================================================
# Shared build helpers
# =====================================================================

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


def _canonical_specification(
    plan: Any, template: Any, profile: Any
) -> GenerationSpecification:
    return GenerationSpecification.model_validate(
        _canonical_spec(plan, template, profile)
    )


async def _validate_against_db(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    specification: GenerationSpecification,
    plan: Any,
    template: Any,
    profile: Any,
) -> ValidationResult:
    """Real Sprint 5.4A validation against the seeded project context."""
    gen_service = ApplicationGenerationService()
    return await gen_service.validate_specification(
        db,
        project_id,
        specification,
        plan_id=plan.id,
        template_id=template.id,
        technology_profile_id=profile.id,
    )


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
        self.ctx = await _seed_full(self.db)
        self.project_id = self.ctx["project"].id


# =====================================================================
# A. Dependency injection & boundary shape
# =====================================================================

class TestScaffoldingDependencyInjection(_SeededTestBase):
    @pytest.mark.anyio
    async def test_injected_lifecycle_service_receives_delegation(
        self, anyio_backend, tmp_path
    ):
        recorder = _RecordingScaffoldingService()
        orchestrator = _make_orchestrator(scaffold_service=recorder)
        assert orchestrator.scaffolding_service is recorder

        spec = _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        validation = await _validate_against_db(
            self.db,
            project_id=self.project_id,
            specification=spec,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
        )
        assert validation.valid is True

        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=tmp_path / "ws",
            created_by=self.ctx["user"].id,
        )
        result = await orchestrator.scaffold_generation(
            self.db,
            request=request,
            specification=spec,
            validation=validation,
            engine=_engine(),
        )

        assert isinstance(result, ScaffoldingLifecycleResult)
        assert result.generation_status == "GENERATED"
        assert len(recorder.calls) == 1
        kwargs = recorder.calls[0]
        assert kwargs["project_id"] == self.project_id
        assert kwargs["source_plan_id"] == self.ctx["plan"].id
        assert kwargs["template_id"] == self.ctx["template"].id
        assert kwargs["technology_profile_id"] == self.ctx["profile"].id
        assert kwargs["workspace_root"] == str(tmp_path / "ws")
        assert kwargs["engine"] is not None
        assert kwargs["user_request"] == "Generate the application."
        assert kwargs["created_by"] == self.ctx["user"].id

    @pytest.mark.anyio
    async def test_default_metadata_delegated_from_specification_agent(
        self, anyio_backend, tmp_path
    ):
        recorder = _RecordingScaffoldingService()
        agent = _specification_agent()
        orchestrator = _make_orchestrator(agent=agent, scaffold_service=recorder)
        spec = _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        validation = await _validate_against_db(
            self.db,
            project_id=self.project_id,
            specification=spec,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
        )
        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=tmp_path / "ws",
        )
        await orchestrator.scaffold_generation(
            self.db,
            request=request,
            specification=spec,
            validation=validation,
            engine=_engine(),
        )

        kwargs = recorder.calls[0]
        assert kwargs["agent_type"] == "Generation Specification Agent"
        assert kwargs["agent_version"] == "generation-specification-v1"
        assert kwargs["prompt_version"] == "1.0"
        assert kwargs["provider"] == "ModelBackedMockProvider"
        assert kwargs["model"] == "deterministic-test-model"

    def test_stage_reconstructs_nothing_itself(self):
        source = _body_source(
            ApplicationGenerationOrchestrator.scaffold_generation
        )
        for token in (
            "ScaffoldingLifecycleService(",
            "ScaffoldingEngine(",
            "ApplicationGenerationService(",
            "ApplicationRepository(",
            "StaticTextRenderer(",
        ):
            assert token not in source, f"reconstruction token present: {token}"
        assert "self.scaffolding_service.generate(" in source

    def test_collaborators_boundary_unchanged(self):
        agent = _specification_agent()
        gen = _FakeGenerationService()
        scaffold = ScaffoldingLifecycleService()
        evaluator = _FakeScaffoldingEvaluator()
        orchestrator = _make_orchestrator(
            agent=agent, gen_service=gen, scaffold_service=scaffold, evaluator=evaluator
        )
        assert orchestrator.collaborators == (
            agent,
            gen,
            scaffold,
            evaluator,
        )

    def test_gate_error_is_orchestration_error(self):
        assert issubclass(GenerationValidationGateError, GenerationOrchestrationError)
        assert issubclass(GenerationValidationGateError, ValueError)

    def test_stage_is_async_boundary(self):
        assert inspect.iscoroutinefunction(
            ApplicationGenerationOrchestrator.scaffold_generation
        )


# =====================================================================
# C + D. Validation gate (invalid / absent blocks before anything)
# =====================================================================

class TestValidationGate(_SeededTestBase):
    @pytest.mark.anyio
    async def test_invalid_result_never_reaches_lifecycle(self, anyio_backend, tmp_path):
        validation = ValidationResult(
            valid=False, errors=("requirement 'FR-999' is not approved",)
        )
        orchestrator = _make_orchestrator()
        spec = _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=tmp_path / "ws",
        )
        with patch.object(
            ScaffoldingLifecycleService,
            "generate",
            new=AsyncMock(side_effect=AssertionError("lifecycle invoked")),
        ) as generate_mock:
            with pytest.raises(GenerationValidationGateError) as exc_info:
                await orchestrator.scaffold_generation(
                    self.db,
                    request=request,
                    specification=spec,
                    validation=validation,
                    engine=_engine(),
                )
            generate_mock.assert_not_awaited()

        assert exc_info.value.errors == ("requirement 'FR-999' is not approved",)
        assert "requirement 'FR-999' is not approved" in str(exc_info.value)
        assert exc_info.value.validation is validation

    @pytest.mark.anyio
    async def test_absent_validation_result_never_reaches_lifecycle(
        self, anyio_backend, tmp_path
    ):
        orchestrator = _make_orchestrator()
        spec = _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=tmp_path / "ws",
        )
        with patch.object(
            ScaffoldingLifecycleService,
            "generate",
            new=AsyncMock(side_effect=AssertionError("lifecycle invoked")),
        ) as generate_mock:
            with pytest.raises(GenerationValidationGateError) as exc_info:
                await orchestrator.scaffold_generation(
                    self.db,
                    request=request,
                    specification=spec,
                    validation=None,
                    engine=_engine(),
                )
            generate_mock.assert_not_awaited()
        assert exc_info.value.errors == ()
        assert "validation did not pass" in str(exc_info.value)

    @pytest.mark.anyio
    async def test_blocked_gate_persists_nothing(self, anyio_backend, tmp_path):
        validation = ValidationResult(valid=False, errors=("not ready",))
        orchestrator = _make_orchestrator()
        spec = _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=tmp_path / "ws",
        )
        with pytest.raises(GenerationValidationGateError):
            await orchestrator.scaffold_generation(
                self.db,
                request=request,
                specification=spec,
                validation=validation,
                engine=_engine(),
            )

        for model in (
            ApplicationGeneration,
            Application,
            ApplicationModule,
            ApplicationArtifact,
        ):
            count = (
                await self.db.execute(
                    select(func.count()).select_from(model)
                )
            ).scalar_one()
            assert count == 0, f"{model.__name__} created by blocked gate"
        assert not (tmp_path / "ws").exists()

    @pytest.mark.anyio
    async def test_gate_is_the_only_validation_logic_in_stage(self, anyio_backend):
        source = _body_source(
            ApplicationGenerationOrchestrator.scaffold_generation
        )
        assert "validation.valid" in source
        assert "GenerationValidationGateError" in source
        for token in (
            "errors.append",
            "to_validation_context",
            "specification_validator",
        ):
            assert token not in source, f"duplicate validation token: {token}"


# =====================================================================
# B. Valid gate reaches lifecycle + deterministic persistence
# =====================================================================

class TestValidGateDelegation(_SeededTestBase):
    async def _run(
        self,
        *,
        workspace_root: Path,
        agent: Any = None,
        scaffold_service: Any = None,
        spec: Optional[GenerationSpecification] = None,
    ) -> ScaffoldingLifecycleResult:
        specification = spec or _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        validation = await _validate_against_db(
            self.db,
            project_id=self.project_id,
            specification=specification,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
        )
        assert validation.valid is True
        orchestrator = _make_orchestrator(
            agent=agent or _specification_agent(), scaffold_service=scaffold_service
        )
        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=workspace_root,
            created_by=self.ctx["user"].id,
        )
        return await orchestrator.scaffold_generation(
            self.db,
            request=request,
            specification=specification,
            validation=validation,
            engine=_engine(),
        )

    @pytest.mark.anyio
    async def test_valid_gate_generates_and_persists(self, anyio_backend, tmp_path):
        result = await self._run(workspace_root=tmp_path / "ws")

        assert isinstance(result, ScaffoldingLifecycleResult)
        assert result.generation_status == "GENERATED"
        assert len(result.artifacts) == 6

        gen_repo = ApplicationGenerationRepository()
        generations = await gen_repo.list_by_project(self.db, self.project_id)
        assert len(generations) == 1
        gen = generations[0]
        assert gen.status == "GENERATED"
        assert gen.specification is not None

        app_repo = ApplicationRepository()
        application = await app_repo.get_by_source_plan(
            self.db, self.project_id, gen.source_plan_id
        )
        assert application is not None
        assert result.application_id == str(application.id)

        modules = await app_repo.list_modules_by_application(self.db, application.id)
        assert sorted(m.module_code for m in modules) == ["core", "data"]

        spec = _canonical_spec(self.ctx["plan"], self.ctx["template"], self.ctx["profile"])
        expected_paths = {a["path"] for a in spec["artifacts"]}
        assert {r.path for r in result.artifacts} == expected_paths

        for rec in result.artifacts:
            file_path = tmp_path / "ws" / rec.path
            assert file_path.exists()
            content = file_path.read_bytes()
            assert len(content) == rec.size
            assert hashlib.sha256(content).hexdigest() == rec.sha256

    @pytest.mark.anyio
    async def test_persistence_metadata_conventions(self, anyio_backend, tmp_path):
        await self._run(workspace_root=tmp_path / "ws")

        gen_repo = ApplicationGenerationRepository()
        gen = (await gen_repo.list_by_project(self.db, self.project_id))[0]
        assert gen.agent_type == "Generation Specification Agent"
        assert gen.agent_version == "generation-specification-v1"
        assert gen.prompt_version == "1.0"
        assert gen.provider == "ModelBackedMockProvider"
        assert gen.model == "deterministic-test-model"
        assert gen.user_request == "Generate the application."
        assert gen.created_by == self.ctx["user"].id

    @pytest.mark.anyio
    async def test_minimal_deterministic_input_snapshot(self, anyio_backend, tmp_path):
        await self._run(workspace_root=tmp_path / "ws")

        gen_repo = ApplicationGenerationRepository()
        gen = (await gen_repo.list_by_project(self.db, self.project_id))[0]
        assert gen.input_snapshot == {
            "project": {"project_id": str(self.project_id)},
            "requirements": [],
            "architecture": {},
            "project_plan": {"plan_id": str(self.ctx["plan"].id)},
            "template": {"template_id": str(self.ctx["template"].id)},
            "technology_profile": {
                "technology_profile_id": str(self.ctx["profile"].id)
            },
        }

    @pytest.mark.anyio
    async def test_repeated_runs_deterministic_and_share_application(
        self, anyio_backend, tmp_path
    ):
        r1 = await self._run(workspace_root=tmp_path / "ws1")
        r2 = await self._run(workspace_root=tmp_path / "ws2")

        assert r1.application_id == r2.application_id
        assert r1.generation_id != r2.generation_id
        assert r1.as_dict()["artifacts"] == r2.as_dict()["artifacts"]

        gen_repo = ApplicationGenerationRepository()
        generations = await gen_repo.list_by_project(self.db, self.project_id)
        assert len(generations) == 2
        assert all(g.status == "GENERATED" for g in generations)


# =====================================================================
# E. Failure propagation (lifecycle owns the failure path)
# =====================================================================

class TestFailurePropagation(_SeededTestBase):
    @pytest.mark.anyio
    async def test_specification_unacceptable_propagates_unchanged(
        self, anyio_backend, tmp_path
    ):
        plan_id = self.ctx["plan"].id
        bad = _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        trace = bad.traceability.model_dump(mode="json")
        trace["requirement_codes"] = ["FR-999"]
        bad = bad.model_copy(update={"traceability": type(bad.traceability).model_validate(trace)})

        orchestrator = _make_orchestrator()
        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=tmp_path / "ws",
        )
        with pytest.raises(GenerationSpecificationUnacceptableError):
            await orchestrator.scaffold_generation(
                self.db,
                request=request,
                specification=bad,
                validation=ValidationResult(valid=True),
                engine=_engine(),
            )

        gen_repo = ApplicationGenerationRepository()
        gen = (await gen_repo.list_by_project(self.db, self.project_id))[0]
        assert gen.status == "FAILED"
        assert gen.error_code == "GenerationSpecificationUnacceptableError"

        app_repo = ApplicationRepository()
        app = await app_repo.get_by_source_plan(
            self.db, self.project_id, plan_id
        )
        assert app is None
        assert not (tmp_path / "ws").exists()


# =====================================================================
# F. Collision behavior (ExistingArtifactError propagates unchanged)
# =====================================================================

class TestCollisionBehavior(_SeededTestBase):
    @pytest.mark.anyio
    async def test_existing_artifact_error_propagates_unchanged(
        self, anyio_backend, tmp_path
    ):
        plan_id = self.ctx["plan"].id
        ws = tmp_path / "ws"
        spec = _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        validation = await _validate_against_db(
            self.db,
            project_id=self.project_id,
            specification=spec,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
        )
        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=ws,
        )
        orchestrator = _make_orchestrator()

        first = await orchestrator.scaffold_generation(
            self.db,
            request=request,
            specification=spec,
            validation=validation,
            engine=_engine(),
        )
        assert first.generation_status == "GENERATED"

        app_repo = ApplicationRepository()
        app = await app_repo.get_by_source_plan(
            self.db, self.project_id, plan_id
        )
        application_id = app.id
        count_before = len(
            await app_repo.list_artifacts_by_application(self.db, application_id)
        )

        with pytest.raises(ExistingArtifactError):
            await orchestrator.scaffold_generation(
                self.db,
                request=request,
                specification=spec,
                validation=validation,
                engine=_engine(),
            )

        count_after = len(
            await app_repo.list_artifacts_by_application(self.db, application_id)
        )
        assert count_after == count_before

        gen_repo = ApplicationGenerationRepository()
        generations = await gen_repo.list_by_project(self.db, self.project_id)
        assert len(generations) == 2
        failed = [g for g in generations if g.status == "FAILED"]
        assert len(failed) == 1
        assert failed[0].error_code == "ExistingArtifactError"


# =====================================================================
# G + H. Deterministic persistence & project isolation
# =====================================================================

class TestPersistenceDeterminism(_SeededTestBase):
    @pytest.mark.anyio
    async def test_modules_only_from_spec_and_counts_deterministic(
        self, anyio_backend, tmp_path
    ):
        spec = _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        validation = await _validate_against_db(
            self.db,
            project_id=self.project_id,
            specification=spec,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
        )
        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=tmp_path / "ws",
        )
        result = await _make_orchestrator().scaffold_generation(
            self.db,
            request=request,
            specification=spec,
            validation=validation,
            engine=_engine(),
        )

        app_repo = ApplicationRepository()
        app = await app_repo.get_by_source_plan(
            self.db, self.project_id, self.ctx["plan"].id
        )
        modules = await app_repo.list_modules_by_application(self.db, app.id)
        assert sorted(m.module_code for m in modules) == ["core", "data"]
        artifacts = await app_repo.list_artifacts_by_application(self.db, app.id)
        assert len(artifacts) == 6
        assert len(result.artifacts) == 6

        gen_repo = ApplicationGenerationRepository()
        generations = await gen_repo.list_by_project(self.db, self.project_id)
        assert len(generations) == 1

    @pytest.mark.anyio
    async def test_single_run_no_duplicate_rows(self, anyio_backend, tmp_path):
        await self._run_once(tmp_path / "ws")
        gen_repo = ApplicationGenerationRepository()
        gens = await gen_repo.list_by_project(self.db, self.project_id)
        assert len(gens) == 1
        assert gens[0].status == "GENERATED"

    async def _run_once(self, workspace_root: Path) -> ScaffoldingLifecycleResult:
        spec = _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        validation = await _validate_against_db(
            self.db,
            project_id=self.project_id,
            specification=spec,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
        )
        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=workspace_root,
        )
        return await _make_orchestrator().scaffold_generation(
            self.db,
            request=request,
            specification=spec,
            validation=validation,
            engine=_engine(),
        )

    @pytest.mark.anyio
    async def test_project_isolation(self, anyio_backend, tmp_path):
        result = await self._run_once(tmp_path / "ws")
        gen_id = uuid.UUID(result.generation_id)

        app_repo = ApplicationRepository()
        foreign_user = uuid.uuid4()
        foreign_artifacts = await app_repo.list_artifacts_by_generation(
            self.db, foreign_user, gen_id
        )
        assert foreign_artifacts == []

        foreign_app = await app_repo.get_by_source_plan(
            self.db, foreign_user, self.ctx["plan"].id
        )
        assert foreign_app is None


# =====================================================================
# I. Workspace security (orchestrator never resolves/writes paths)
# =====================================================================

class TestWorkspaceSecurity(_SeededTestBase):
    @pytest.mark.anyio
    async def test_files_written_only_under_workspace_root(
        self, anyio_backend, tmp_path
    ):
        ws = tmp_path / "ws"
        spec = _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        validation = await _validate_against_db(
            self.db,
            project_id=self.project_id,
            specification=spec,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
        )
        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=ws,
        )
        result = await _make_orchestrator().scaffold_generation(
            self.db,
            request=request,
            specification=spec,
            validation=validation,
            engine=_engine(),
        )
        for rec in result.artifacts:
            assert ".." not in rec.path.replace("\\", "/")
            target = ws / rec.path
            assert target.exists() and target.resolve().is_relative_to(ws.resolve())

    def test_stage_has_no_filesystem_tokens(self):
        source = _body_source(
            ApplicationGenerationOrchestrator.scaffold_generation
        )
        for token in (
            "SafeFileWriter",
            "Path(",
            "open(",
            "write_text",
            "write_bytes",
            "makedirs",
            "os.",
            "filesystem",
        ):
            assert token not in source, f"filesystem token present: {token}"

    def test_workspace_root_never_resolved(self):
        source = _body_source(
            ApplicationGenerationOrchestrator.scaffold_generation
        )
        assert "request.workspace_root" in source
        for token in ("resolve(", "absolute(", "cwd", "rglob", "iterdir"):
            assert token not in source, f"path resolution token present: {token}"


# =====================================================================
# J. No evaluation
# =====================================================================

class TestNoEvaluation(_SeededTestBase):
    @pytest.mark.anyio
    async def test_evaluator_never_invoked(self, anyio_backend, tmp_path):
        spec = _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        validation = await _validate_against_db(
            self.db,
            project_id=self.project_id,
            specification=spec,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
        )
        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=tmp_path / "ws",
        )
        with patch.object(
            ScaffoldingEvaluator,
            "evaluate",
            new=AsyncMock(side_effect=AssertionError("evaluation invoked")),
        ) as evaluate_mock:
            await _make_orchestrator().scaffold_generation(
                self.db,
                request=request,
                specification=spec,
                validation=validation,
                engine=_engine(),
            )
        evaluate_mock.assert_not_awaited()

    def test_stage_has_no_evaluation_references(self):
        source = _body_source(
            ApplicationGenerationOrchestrator.scaffold_generation
        )
        for token in ("ScaffoldingEvaluator", "ScaffoldingEvaluationResult", "evaluate("):
            assert token not in source, f"evaluation token present: {token}"


# =====================================================================
# K + L. No direct scaffolding internals / no direct persistence
# =====================================================================

class TestNoDirectScaffoldingOrPersistence:
    def test_stage_delegates_engine_to_lifecycle(self):
        source = _body_source(
            ApplicationGenerationOrchestrator.scaffold_generation
        )
        for token in (
            "engine.scaffold",
            "engine.preflight",
            ".scaffold(",
            "SafeFileWriter",
            "ApplicationDirectoryAssembler",
            "TemplateArtifactRenderer",
            "DependencyManifestGenerator",
            "StaticTextRenderer",
        ):
            assert token not in source, f"scaffolding internals token present: {token}"
        assert "self.scaffolding_service.generate(" in source

    def test_stage_has_no_repository_persistence(self):
        source = _body_source(
            ApplicationGenerationOrchestrator.scaffold_generation
        )
        for token in (
            "create_artifact",
            "create_module",
            "create_application",
            "ApplicationRepository",
            "ApplicationGenerationRepository",
            "async_session_maker",
            "commit(",
            "flush(",
            "session.",
            "INSERT",
        ):
            assert token not in source, f"persistence token present: {token}"


# =====================================================================
# M. No LLM / provider / agent interaction
# =====================================================================

class TestNoLlmOrAgentInteraction(_SeededTestBase):
    @pytest.mark.anyio
    async def test_provider_never_reached(self, anyio_backend, tmp_path):
        spec = _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        validation = await _validate_against_db(
            self.db,
            project_id=self.project_id,
            specification=spec,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
        )
        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=tmp_path / "ws",
        )
        with patch.object(
            MockProvider,
            "generate_structured",
            new=AsyncMock(side_effect=AssertionError("provider reached")),
        ) as provider_mock:
            result = await _make_orchestrator().scaffold_generation(
                self.db,
                request=request,
                specification=spec,
                validation=validation,
                engine=_engine(),
            )
        provider_mock.assert_not_awaited()
        assert result.generation_status == "GENERATED"

    @pytest.mark.anyio
    async def test_specification_agent_never_invoked(self, anyio_backend, tmp_path):
        spec = _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        validation = await _validate_against_db(
            self.db,
            project_id=self.project_id,
            specification=spec,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
        )
        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=tmp_path / "ws",
        )
        with patch.object(
            GenerationSpecificationAgent,
            "execute",
            new=AsyncMock(side_effect=AssertionError("agent invoked")),
        ) as agent_mock:
            result = await _make_orchestrator().scaffold_generation(
                self.db,
                request=request,
                specification=spec,
                validation=validation,
                engine=_engine(),
            )
        agent_mock.assert_not_awaited()
        assert result.generation_status == "GENERATED"

    @pytest.mark.anyio
    async def test_earlier_stages_never_invoked(self, anyio_backend, tmp_path):
        spec = _canonical_specification(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        validation = await _validate_against_db(
            self.db,
            project_id=self.project_id,
            specification=spec,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
        )
        request = _request(
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            workspace_root=tmp_path / "ws",
        )
        with ExitStack() as stack:
            mocks = [
                stack.enter_context(
                    patch.object(
                        ApplicationGenerationOrchestrator,
                        name,
                        new=AsyncMock(side_effect=AssertionError(f"{name} invoked")),
                    )
                )
                for name in ("generate_specification", "validate_specification")
            ]
            await _make_orchestrator().scaffold_generation(
                self.db,
                request=request,
                specification=spec,
                validation=validation,
                engine=_engine(),
            )
        for mock in mocks:
            mock.assert_not_awaited()

    def test_module_has_no_provider_imports(self):
        import ast

        source = inspect.getsource(
            __import__("app.services.generation_orchestrator", fromlist=["x"])
        )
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
        assert "ScaffoldingLifecycleService" in source


# =====================================================================
# O. Disaster neutrality + earlier-boundary preservation + Alembic head
# =====================================================================

class TestDisasterNeutralityAndBoundaries:
    def test_stage_has_no_disaster_specific_branching(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.scaffold_generation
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
            "disaster_type",
        ):
            assert token not in source, f"disaster token present: {token}"

    def test_module_has_disaster_agnostic_imports(self):
        source = inspect.getsource(
            __import__("app.services.generation_orchestrator", fromlist=["x"])
        ).lower()
        for token in ("flood", "floodshield", "water"):
            assert token not in source, f"disaster token present: {token}"

    def test_stage_progression_contract_intact(self):
        ordered = OrchestrationStage.ordered()
        assert ordered == (
            OrchestrationStage.CONTEXT,
            OrchestrationStage.SPECIFICATION,
            OrchestrationStage.VALIDATION,
            OrchestrationStage.SCAFFOLDING,
            OrchestrationStage.PERSISTENCE,
            OrchestrationStage.EVALUATION,
        )


class TestOrchestrateBoundaryConnected:
    @pytest.mark.asyncio
    async def test_orchestrate_requires_db_and_keyword_request_and_engine(self):
        request = GenerationRequest(
            project_id=uuid.uuid4(),
            source_plan_id=uuid.uuid4(),
            template_id=uuid.uuid4(),
            technology_profile_id=uuid.uuid4(),
            workspace_root="workspaces/example",
        )
        with pytest.raises(TypeError):
            await _make_orchestrator().orchestrate(request)

    @pytest.mark.asyncio
    async def test_orchestrate_context_failure_propagates_unchanged(self):
        request = GenerationRequest(
            project_id=uuid.uuid4(),
            source_plan_id=uuid.uuid4(),
            template_id=uuid.uuid4(),
            technology_profile_id=uuid.uuid4(),
            workspace_root="workspaces/example",
        )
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
                await _make_orchestrator().orchestrate(
                    object(), request=request, engine=object()
                )
            assemble_mock.assert_awaited_once()
            scaffold_mock.assert_not_awaited()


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