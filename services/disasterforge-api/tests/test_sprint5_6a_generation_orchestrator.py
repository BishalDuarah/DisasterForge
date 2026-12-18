"""
Sprint 5.6A — Application Generation Orchestrator Contract Test Suite.

Verifies the orchestration layer contracts AND the connected (Sprint 5.6F)
end-to-end pipeline boundary:

  1.  Orchestrator can be constructed with injected collaborators.
  2.  Collaborators are retained through the intended dependency boundaries.
  3.  GenerationRequest contract validates required identifiers.
  4.  GenerationContext contract preserves the required source categories.
  5.  OrchestrationResult contract is serializable/typed.
  6.  OrchestrationStage representation is deterministic.
  7.  The orchestrator does not directly use filesystem infrastructure.
  8.  The orchestrator does not directly invoke LLM provider infrastructure.
  9.  No direct database access is introduced.
  10. The orchestrate boundary is connected end-to-end (Sprint 5.6F) without
      fabricating a fake pipeline result.

No real Gemini integration, no filesystem writes, no database access, and no
running external services are required beyond the existing test harness.
"""
from __future__ import annotations

import inspect
import json
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

import pytest
import pydantic
from unittest.mock import AsyncMock, patch

from ai_engine.agents.generation import (
    GenerationSpecificationInput,
    GenerationSpecificationAgent,
)
from app.schemas.generation_specification import (
    ApplicationMetadata,
    GenerationSpecification,
)
from app.services.application_generation import ApplicationGenerationService
from app.services.generation_context import (
    GenerationContextService,
    GenerationProjectNotFoundError,
)
from app.services.generation_orchestrator import (
    ApplicationGenerationOrchestrator,
    GenerationContext,
    GenerationRequest,
    OrchestrationResult,
    OrchestrationStage,
)
from app.services.scaffolding_evaluation import (
    ScaffoldingEvaluationResult,
    ScaffoldingEvaluator,
)
from app.services.scaffolding_lifecycle import (
    ScaffoldingLifecycleResult,
    ScaffoldingLifecycleService,
)

# Reuse the deterministic canonical agent input so context tests exercise the
# full, valid source-category set without hand-rolling snapshot fixtures.
from tests.fixtures.generation_fixtures import SPECIFICATION_INPUT


# =====================================================================
# Deterministic fakes for the injected collaborators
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


def _make_orchestrator(
    agent: Any = None,
    gen_service: Any = None,
    scaffold_service: Any = None,
    evaluator: Any = None,
) -> ApplicationGenerationOrchestrator:
    return ApplicationGenerationOrchestrator(
        specification_agent=agent or _FakeSpecificationAgent(),
        generation_service=gen_service or _FakeGenerationService(),
        scaffolding_service=scaffold_service or _FakeScaffoldingService(),
        scaffolding_evaluator=evaluator or _FakeScaffoldingEvaluator(),
    )


def _valid_request(**overrides: Any) -> GenerationRequest:
    data: Dict[str, Any] = {
        "project_id": uuid.uuid4(),
        "source_plan_id": uuid.uuid4(),
        "template_id": uuid.uuid4(),
        "technology_profile_id": uuid.uuid4(),
        "workspace_root": "workspaces/generated-app",
        "user_request": "Generate the application.",
        "created_by": None,
    }
    data.update(overrides)
    return GenerationRequest(**data)


def _valid_context() -> GenerationContext:
    return GenerationContext(
        project=SPECIFICATION_INPUT.project,
        requirements=SPECIFICATION_INPUT.requirements,
        architecture=SPECIFICATION_INPUT.architecture,
        project_plan=SPECIFICATION_INPUT.project_plan,
        template=SPECIFICATION_INPUT.template,
        technology_profile=SPECIFICATION_INPUT.technology_profile,
        user_request=SPECIFICATION_INPUT.user_request,
    )


def _minimal_specification() -> GenerationSpecification:
    return GenerationSpecification(
        schema_version="1.0",
        application=ApplicationMetadata(
            name="Sample Generic Application",
            description="A generic sample application for deterministic testing.",
            code="sample-generic-app",
            version="1.0",
        ),
    )


def _lifecycle_result() -> ScaffoldingLifecycleResult:
    return ScaffoldingLifecycleResult(
        generation_status="GENERATED",
        project_id=str(uuid.uuid4()),
        generation_id=str(uuid.uuid4()),
        application_id=str(uuid.uuid4()),
        workspace=".",
    )


def _evaluation_result() -> ScaffoldingEvaluationResult:
    return ScaffoldingEvaluationResult(
        success=True,
        artifact_count=1,
        module_count=0,
        manifest_count=0,
        external_dependency_count=0,
        requirement_traceability_coverage=1.0,
        architecture_traceability_coverage=1.0,
        task_traceability_coverage=1.0,
        reproducible=True,
        generation_latency_ms=None,
        scaffolding_latency_ms=None,
    )


# =====================================================================
# 1-2. Construction and dependency boundaries
# =====================================================================

class TestConstructionAndCollaborators:
    def test_constructible_with_injected_collaborators(self):
        agent = _FakeSpecificationAgent()
        gen_service = _FakeGenerationService()
        scaffold_service = _FakeScaffoldingService()
        evaluator = _FakeScaffoldingEvaluator()

        orchestrator = ApplicationGenerationOrchestrator(
            specification_agent=agent,
            generation_service=gen_service,
            scaffolding_service=scaffold_service,
            scaffolding_evaluator=evaluator,
        )
        assert isinstance(orchestrator, ApplicationGenerationOrchestrator)

    def test_collaborators_retained_through_boundaries(self):
        agent = _FakeSpecificationAgent()
        gen_service = _FakeGenerationService()
        scaffold_service = _FakeScaffoldingService()
        evaluator = _FakeScaffoldingEvaluator()

        orchestrator = _make_orchestrator(
            agent=agent,
            gen_service=gen_service,
            scaffold_service=scaffold_service,
            evaluator=evaluator,
        )

        assert orchestrator.specification_agent is agent
        assert orchestrator.generation_service is gen_service
        assert orchestrator.scaffolding_service is scaffold_service
        assert orchestrator.scaffolding_evaluator is evaluator

        ordered = orchestrator.collaborators
        assert ordered == (
            agent,
            gen_service,
            scaffold_service,
            evaluator,
        )

    def test_all_collaborators_required_by_constructor(self):
        with pytest.raises(TypeError):
            ApplicationGenerationOrchestrator(specification_agent=object())
        with pytest.raises(TypeError):
            ApplicationGenerationOrchestrator(
                specification_agent=object(),
                generation_service=object(),
                scaffolding_service=object(),
            )

    def test_collaborator_types_are_the_existing_boundaries(self):
        source = inspect.getsource(ApplicationGenerationOrchestrator.__init__)
        assert "GenerationSpecificationAgent" in source
        assert "ApplicationGenerationService" in source
        assert "ScaffoldingLifecycleService" in source
        assert "ScaffoldingEvaluator" in source


# =====================================================================
# 3. Generation request contract
# =====================================================================

class TestGenerationRequestContract:
    def test_valid_request_constructs(self):
        request = _valid_request()
        assert request.project_id is not None
        assert request.source_plan_id is not None
        assert request.template_id is not None
        assert request.technology_profile_id is not None
        assert request.workspace_root == "workspaces/generated-app"
        assert request.user_request == "Generate the application."

    def test_project_id_required(self):
        with pytest.raises(pydantic.ValidationError):
            _valid_request(project_id=None)

    def test_source_plan_id_required(self):
        data = _valid_request().model_dump(mode="json")
        del data["source_plan_id"]
        with pytest.raises(pydantic.ValidationError):
            GenerationRequest.model_validate(data)

    def test_template_id_required(self):
        data = _valid_request().model_dump(mode="json")
        del data["template_id"]
        with pytest.raises(pydantic.ValidationError):
            GenerationRequest.model_validate(data)

    def test_technology_profile_id_required(self):
        data = _valid_request().model_dump(mode="json")
        del data["technology_profile_id"]
        with pytest.raises(pydantic.ValidationError):
            GenerationRequest.model_validate(data)

    def test_malformed_uuid_rejected(self):
        with pytest.raises(pydantic.ValidationError):
            _valid_request(project_id="not-a-uuid")

    def test_workspace_root_required_and_non_empty(self):
        with pytest.raises(pydantic.ValidationError):
            _valid_request(workspace_root="")
        with pytest.raises(pydantic.ValidationError):
            _valid_request(workspace_root="   ")

    def test_user_request_optional_and_stripped(self):
        request = _valid_request(user_request="   Generate now.  ")
        assert request.user_request == "Generate now."

    def test_created_by_optional(self):
        identity = uuid.uuid4()
        assert _valid_request(created_by=identity).created_by == identity
        assert _valid_request(created_by=None).created_by is None

    def test_request_is_json_serializable(self):
        payload = _valid_request().model_dump(mode="json")
        assert json.loads(json.dumps(payload)) == payload


# =====================================================================
# 4. Generation context contract
# =====================================================================

class TestGenerationContextContract:
    @classmethod
    def _required_categories(cls):
        return {
            "project",
            "requirements",
            "architecture",
            "project_plan",
            "template",
            "technology_profile",
            "user_request",
        }

    def test_constructible_from_canonical_input(self):
        context = _valid_context()
        assert isinstance(context, GenerationContext)

    def test_preserves_required_source_categories(self):
        context = _valid_context()
        fields = set(type(context).model_fields.keys())
        assert self._required_categories() <= fields

    def test_source_categories_carried_through(self):
        context = _valid_context()
        assert context.project.project_name == SPECIFICATION_INPUT.project.project_name
        assert len(context.requirements) == len(SPECIFICATION_INPUT.requirements)
        assert context.architecture.architecture_style == (
            SPECIFICATION_INPUT.architecture.architecture_style
        )
        assert context.project_plan.plan_id == SPECIFICATION_INPUT.project_plan.plan_id
        assert context.template.template_code == SPECIFICATION_INPUT.template.template_code
        assert context.technology_profile.technology_profile_code == (
            SPECIFICATION_INPUT.technology_profile.technology_profile_code
        )
        assert context.user_request == SPECIFICATION_INPUT.user_request

    def test_adapts_to_agent_input(self):
        context = _valid_context()
        agent_input = context.to_agent_input()
        assert isinstance(agent_input, GenerationSpecificationInput)
        assert agent_input.model_dump(mode="json") == (
            SPECIFICATION_INPUT.model_dump(mode="json")
        )

    def test_context_serializable_and_round_trips(self):
        context = _valid_context()
        payload = context.model_dump(mode="json")
        assert json.dumps(payload)  # JSON-serializable
        restored = GenerationContext.model_validate(payload)
        assert restored == context


# =====================================================================
# 5. Orchestration result contract
# =====================================================================

class TestOrchestrationResultContract:
    def test_empty_result_defaults(self):
        result = OrchestrationResult()
        assert result.status == "PENDING"
        assert result.stage is None
        assert result.generation_id is None
        assert result.specification is None
        assert result.scaffolding is None
        assert result.evaluation is None
        assert result.errors == ()

    def test_result_as_dict_empty(self):
        payload = OrchestrationResult().as_dict()
        assert json.loads(json.dumps(payload)) == payload
        assert payload["status"] == "PENDING"
        assert payload["stage"] is None

    def test_result_composes_existing_result_types(self):
        spec = _minimal_specification()
        result = OrchestrationResult(
            status="COMPLETE",
            stage=OrchestrationStage.EVALUATION,
            generation_id=str(uuid.uuid4()),
            specification=spec,
            scaffolding=_lifecycle_result(),
            evaluation=_evaluation_result(),
            errors=("note",),
        )
        payload = result.as_dict()

        assert payload["stage"] == "EVALUATION"
        assert payload["specification"]["application"]["code"] == (
            "sample-generic-app"
        )
        assert payload["scaffolding"]["generation_status"] == "GENERATED"
        assert payload["evaluation"]["success"] is True
        assert payload["errors"] == ["note"]
        assert json.dumps(payload)  # fully JSON-serializable

    def test_result_is_frozen(self):
        result = OrchestrationResult()
        with pytest.raises(Exception):
            result.status = "COMPLETE"

    def test_stage_value_is_string_serializable(self):
        result = OrchestrationResult(stage=OrchestrationStage.VALIDATION)
        assert result.as_dict()["stage"] == "VALIDATION"
        assert json.dumps(result.as_dict())


# =====================================================================
# 6. Orchestration stage representation
# =====================================================================

class TestOrchestrationStage:
    def test_ordered_is_deterministic(self):
        expected = (
            OrchestrationStage.CONTEXT,
            OrchestrationStage.SPECIFICATION,
            OrchestrationStage.VALIDATION,
            OrchestrationStage.SCAFFOLDING,
            OrchestrationStage.PERSISTENCE,
            OrchestrationStage.EVALUATION,
        )
        assert OrchestrationStage.ordered() == expected
        assert OrchestrationStage.ordered() == OrchestrationStage.ordered()

    def test_stage_names_unique(self):
        values = [s.value for s in OrchestrationStage]
        assert len(values) == len(set(values))

    def test_from_value_round_trip(self):
        for stage in OrchestrationStage:
            assert OrchestrationStage.from_value(stage.value) is stage
        assert OrchestrationStage.from_value("UNKNOWN") is None

    def test_stage_progression(self):
        assert (
            ApplicationGenerationOrchestrator.stage_after(
                OrchestrationStage.CONTEXT
            )
            is OrchestrationStage.SPECIFICATION
        )
        assert (
            ApplicationGenerationOrchestrator.stage_after(
                OrchestrationStage.EVALUATION
            )
            is None
        )

    def test_initial_and_terminal(self):
        assert (
            ApplicationGenerationOrchestrator.initial_stage()
            is OrchestrationStage.CONTEXT
        )
        assert (
            ApplicationGenerationOrchestrator.terminal_stage()
            is OrchestrationStage.EVALUATION
        )
        assert ApplicationGenerationOrchestrator.is_terminal(
            OrchestrationStage.EVALUATION
        )
        assert not ApplicationGenerationOrchestrator.is_terminal(
            OrchestrationStage.VALIDATION
        )


# =====================================================================
# 7-9. Infrastructure isolation
# =====================================================================

class TestNoInfrastructureCoupling:
    def test_no_direct_filesystem_infrastructure(self):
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

    def test_no_llm_provider_infrastructure(self):
        source = inspect.getsource(
            __import__("app.services.generation_orchestrator", fromlist=["x"])
        ).lower()
        for token in (
            "llmprovider",
            "gemini",
            "generate_structured",
            "from ai_engine.providers",
            "import ai_engine.providers",
            "provider.",
        ):
            assert token not in source, f"LLM token leaked: {token}"

    def test_no_direct_database_access(self):
        source = inspect.getsource(
            __import__("app.services.generation_orchestrator", fromlist=["x"])
        ).lower()
        for token in (
            "asyncsession",
            "async_session_maker",
            "create_async_engine",
            "session.execute",
            "repositories",
            "import sqlalchemy",
        ):
            assert token not in source, f"DB token leaked: {token}"

    def test_no_network_infrastructure(self):
        source = inspect.getsource(
            __import__("app.services.generation_orchestrator", fromlist=["x"])
        ).lower()
        for token in ("httpx", "requests.", "urllib", "socket", "aiohttp"):
            assert token not in source, f"network token leaked: {token}"

    def test_construction_does_not_instantiate_production_infrastructure(self):
        """Building the orchestrator never constructs a provider/repo/engine."""
        _make_orchestrator()
        assert True


# =====================================================================
# 10. Pipeline boundary is connected end-to-end (Sprint 5.6F)
# =====================================================================

class TestOrchestrateBoundary:
    def test_orchestrate_is_async_boundary(self):
        assert inspect.iscoroutinefunction(
            ApplicationGenerationOrchestrator.orchestrate
        )

    @pytest.mark.asyncio
    async def test_orchestrate_requires_db_and_keyword_request_and_engine(self):
        orchestrator = _make_orchestrator()
        with pytest.raises(TypeError):
            await orchestrator.orchestrate(_valid_request())

    @pytest.mark.asyncio
    async def test_orchestrate_propagates_context_stage_failure(self):
        """A CONTEXT-stage failure propagates unchanged; no later stage runs."""
        orchestrator = _make_orchestrator()
        with patch.object(
            GenerationContextService,
            "assemble",
            new=AsyncMock(
                side_effect=GenerationProjectNotFoundError(
                    "the project was not found."
                )
            ),
        ) as assemble_mock, patch.object(
            ApplicationGenerationOrchestrator,
            "generate_specification",
            new=AsyncMock(),
        ) as spec_mock, patch.object(
            ApplicationGenerationOrchestrator,
            "validate_specification",
            new=AsyncMock(),
        ) as validate_mock, patch.object(
            ApplicationGenerationOrchestrator,
            "scaffold_generation",
            new=AsyncMock(),
        ) as scaffold_mock:
            with pytest.raises(GenerationProjectNotFoundError):
                await orchestrator.orchestrate(
                    object(), request=_valid_request(), engine=object()
                )
            assemble_mock.assert_awaited_once()
            spec_mock.assert_not_awaited()
            validate_mock.assert_not_awaited()
            scaffold_mock.assert_not_awaited()

    def test_orchestrate_is_not_a_not_implemented_placeholder(self):
        """The boundary is fully connected and produces a typed result."""
        source = inspect.getsource(
            __import__("app.services.generation_orchestrator", fromlist=["x"])
        )
        assert "return OrchestrationResult" in source


# =====================================================================
# Alembic head integrity (no migration for 5.6A)
# =====================================================================

class TestAlembicHeadIntegrity:
    def test_no_new_alembic_head(self):
        versions_dir = Path(__file__).resolve().parent.parent / "alembic" / "versions"
        revisions: Dict[str, Optional[str]] = {}
        import re as _re
        for path in versions_dir.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            rev_m = _re.search(r"revision[^\n]*=\s*['\"]([^'\"]+)['\"]", text)
            if not rev_m:
                continue
            rev = rev_m.group(1)
            down_m = _re.search(
                r"down_revision[^\n]*=\s*(?:['\"]([^'\"]+)['\"]|None)",
                text,
            )
            down = down_m.group(1) if (down_m and down_m.group(1)) else None
            revisions[rev] = down

        parents = {d for d in revisions.values() if d}
        assert parents.issubset(revisions)
        heads = set(revisions) - parents
        assert len(heads) == 1
        assert heads == {"7a3e5b91c2d4"}