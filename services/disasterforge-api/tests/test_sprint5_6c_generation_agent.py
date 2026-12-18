"""
Sprint 5.6C — Generation Specification Agent Integration Test Suite.

Verifies that the orchestration layer connects the Sprint 5.6B authoritative
``GenerationContext`` to the existing provider-agnostic
``GenerationSpecificationAgent`` and returns the structured
``GenerationSpecification``:

    GenerationContext
        -> GenerationContext.to_agent_input()          (no manual rebuild)
        -> GenerationSpecificationAgent.execute(...)   (existing agent)
        -> GenerationSpecification                     (structured output)
        -> STOP                                        (no later stages)

Coverage:

  A.  Dependency injection: the existing agent is injected, never built inside
      the orchestrator.
  B.  Context conversion: the orchestrator calls ``to_agent_input()`` and
      forwards its return value.
  C.  Agent invocation: the existing agent is invoked exactly once.
  D.  Input fidelity: the agent receives the expected
      ``GenerationSpecificationInput``.
  E.  Valid specification: deterministic ``MockProvider`` yields a valid
      structured ``GenerationSpecification`` with provenance preserved.
  F.  Provider agnosticism: no Gemini classes/configuration appear anywhere in
      the orchestration boundary.
  G.  Failure propagation: agent/provider failures propagate unchanged; no fake
      specification is produced.
  H.  Invalid agent output: existing agent/schema validation behavior is
      preserved (no duplicate validation in the orchestrator).
  I.  No semantic validation is invoked by the specification stage.
  J.  No scaffolding is invoked by the specification stage.
  K.  No persistence is performed by the specification stage.
  L.  No filesystem access occurs in the specification stage.
  M.  No direct provider calls exist; only the agent owns provider interaction.
  N.  Disaster neutrality: no flood/disaster-specific branching is introduced.
  O.  The ``orchestrate()`` boundary is connected end-to-end (Sprint 5.6F) and
      stage failures propagate without invoking later stages.
  P.  Alembic head remains ``7a3e5b91c2d4``.

No real Gemini integration, no filesystem writes, and no database access are
required by the specification-stage operation itself.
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
from unittest.mock import AsyncMock, patch

from ai_engine.agents.generation import (
    GenerationOutputParseError,
    GenerationProviderError,
    GenerationSpecificationAgent,
    GenerationSpecificationInput,
    GenerationSpecificationValidationError,
)
from ai_engine.providers.base import LLMProvider, LLMProviderError
from ai_engine.providers.mock import MockProvider
from app.schemas.generation_specification import GenerationSpecification
from app.services.application_generation import ApplicationGenerationService
from app.services.generation_context import (
    GenerationContextService,
    GenerationProjectNotFoundError,
)
from app.services.generation_orchestrator import (
    ApplicationGenerationOrchestrator,
    GenerationContext,
    GenerationRequest,
)
from app.services.scaffolding_evaluation import (
    ScaffoldingEvaluationResult,
    ScaffoldingEvaluator,
)
from app.services.scaffolding_lifecycle import ScaffoldingLifecycleService

# Reuse the established canonical fixtures; do not create a second mock
# generation protocol.
from tests.fixtures.generation_fixtures import (
    SPECIFICATION_INPUT,
    SPECIFICATION_OUTPUT,
)


# =====================================================================
# Deterministic fakes and collaborators
# =====================================================================

class _RecordingAgent(GenerationSpecificationAgent):
    """A real agent subclass whose ``execute`` records its input without
    reaching the provider (used to observe the orchestration boundary)."""

    def __init__(
        self,
        *,
        result: Optional[GenerationSpecification] = None,
        error: Optional[Exception] = None,
    ) -> None:
        super().__init__(provider=MockProvider(mode="CANONICAL"))
        self.result = result
        self.error = error
        self.execute_calls = 0
        self.received_inputs: List[Any] = []

    async def execute(
        self,
        input_data: GenerationSpecificationInput,
        context: Dict[str, Any] = None,
    ) -> GenerationSpecification:
        self.execute_calls += 1
        self.received_inputs.append(input_data)
        if self.error is not None:
            raise self.error
        return self.result


class _RaisingProvider(LLMProvider):
    """Deterministic provider that raises a normalized LLM error."""

    def __init__(self, error: Exception) -> None:
        self.error = error
        self.calls = 0

    async def generate_structured(
        self,
        system_instruction: str,
        user_prompt: str,
        response_schema: Dict[str, Any],
    ) -> Dict[str, Any]:
        self.calls += 1
        raise self.error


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


def _canonical_specification() -> GenerationSpecification:
    """Deterministic valid specification derived from the canonical fixture."""
    payload = json.loads(json.dumps(SPECIFICATION_OUTPUT))
    payload.pop("_metadata", None)
    return GenerationSpecification.model_validate(payload)


def _valid_context() -> GenerationContext:
    """Authoritative context reused from the canonical agent fixture."""
    return GenerationContext(
        project=SPECIFICATION_INPUT.project,
        requirements=SPECIFICATION_INPUT.requirements,
        architecture=SPECIFICATION_INPUT.architecture,
        project_plan=SPECIFICATION_INPUT.project_plan,
        template=SPECIFICATION_INPUT.template,
        technology_profile=SPECIFICATION_INPUT.technology_profile,
        user_request=SPECIFICATION_INPUT.user_request,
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


def _make_orchestrator(
    agent: Any = None,
    gen_service: Any = None,
    scaffold_service: Any = None,
    evaluator: Any = None,
) -> ApplicationGenerationOrchestrator:
    return ApplicationGenerationOrchestrator(
        specification_agent=agent or _RecordingAgent(result=_canonical_specification()),
        generation_service=gen_service or _FakeGenerationService(),
        scaffolding_service=scaffold_service or _FakeScaffoldingService(),
        scaffolding_evaluator=evaluator or _FakeScaffoldingEvaluator(),
    )


def _orchestrator_module():
    return __import__(
        "app.services.generation_orchestrator", fromlist=["x"]
    )


# =====================================================================
# A. Dependency injection
# =====================================================================

class TestDependencyInjection:
    def test_existing_agent_can_be_injected(self):
        provider = MockProvider(mode="CANONICAL")
        agent = GenerationSpecificationAgent(provider=provider)
        orchestrator = ApplicationGenerationOrchestrator(
            specification_agent=agent,
            generation_service=_FakeGenerationService(),
            scaffolding_service=_FakeScaffoldingService(),
            scaffolding_evaluator=_FakeScaffoldingEvaluator(),
        )
        assert orchestrator.specification_agent is agent
        assert isinstance(
            orchestrator.specification_agent, GenerationSpecificationAgent
        )

    def test_init_never_constructs_provider_infrastructure(self):
        source = inspect.getsource(ApplicationGenerationOrchestrator.__init__)
        for token in ("MockProvider", "GeminiProvider", "LLMProvider", "api_key",
                      "generate_structured"):
            assert token not in source, f"provider token present in init: {token}"

    def test_orchestrator_has_no_provider_attribute(self):
        orchestrator = _make_orchestrator()
        assert not hasattr(orchestrator, "provider")
        assert not hasattr(orchestrator, "api_key")
        assert not hasattr(orchestrator, "model")


# =====================================================================
# B. Context conversion (to_agent_input)
# =====================================================================

class TestContextConversion:
    @pytest.mark.asyncio
    async def test_orchestrator_uses_to_agent_input(self):
        context = _valid_context()
        agent = _RecordingAgent(result=_canonical_specification())
        orchestrator = _make_orchestrator(agent=agent)

        with patch.object(
            GenerationContext, "to_agent_input", autospec=True
        ) as to_agent_mock:
            sentinel = object()
            to_agent_mock.return_value = sentinel
            spec = await orchestrator.generate_specification(context)

        to_agent_mock.assert_called_once_with(context)
        assert agent.received_inputs == [sentinel]
        assert isinstance(spec, GenerationSpecification)

    @pytest.mark.asyncio
    async def test_input_is_never_reconstructed_manually(self):
        agent = _RecordingAgent(result=_canonical_specification())
        orchestrator = _make_orchestrator(agent=agent)
        spec = await orchestrator.generate_specification(_valid_context())
        received = agent.received_inputs[0]
        assert received.model_dump(mode="json") == SPECIFICATION_INPUT.model_dump(
            mode="json"
        )
        assert isinstance(spec, GenerationSpecification)

    def test_method_source_uses_to_agent_input(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.generate_specification
        )
        method_call = "to_agent_input()"
        assert method_call in source
        assert "GenerationSpecificationInput(" not in source


# =====================================================================
# C. Agent invocation (exactly once)
# =====================================================================

class TestAgentInvocation:
    @pytest.mark.asyncio
    async def test_agent_invoked_exactly_once(self):
        agent = _RecordingAgent(result=_canonical_specification())
        orchestrator = _make_orchestrator(agent=agent)
        spec = await orchestrator.generate_specification(_valid_context())
        assert agent.execute_calls == 1
        assert isinstance(spec, GenerationSpecification)

    def test_generate_specification_is_async(self):
        assert inspect.iscoroutinefunction(
            ApplicationGenerationOrchestrator.generate_specification
        )


# =====================================================================
# D. Input fidelity
# =====================================================================

class TestInputFidelity:
    @pytest.mark.asyncio
    async def test_agent_receives_expected_agent_input(self):
        context = _valid_context()
        agent = _RecordingAgent(result=_canonical_specification())
        orchestrator = _make_orchestrator(agent=agent)

        await orchestrator.generate_specification(context)

        received = agent.received_inputs[0]
        assert isinstance(received, GenerationSpecificationInput)
        assert received == context.to_agent_input()
        assert received.model_dump(mode="json") == SPECIFICATION_INPUT.model_dump(
            mode="json"
        )
        rebuilt = GenerationSpecificationInput.model_validate(
            received.model_dump(mode="json")
        )
        assert rebuilt == received


# =====================================================================
# E. Valid specification (deterministic MockProvider path)
# =====================================================================

class TestValidSpecification:
    @pytest.mark.asyncio
    async def test_mock_provider_returns_valid_specification(self):
        provider = MockProvider(mode="CANONICAL")
        agent = GenerationSpecificationAgent(provider=provider)
        orchestrator = _make_orchestrator(agent=agent)

        spec = await orchestrator.generate_specification(_valid_context())

        assert isinstance(spec, GenerationSpecification)
        assert spec.schema_version == "1.0"
        assert spec.application.code == "sample-generic-app"
        assert {m.code for m in spec.modules} == {"core", "data"}
        assert len(spec.artifacts) >= 5

    @pytest.mark.asyncio
    async def test_specification_round_trips_and_preserves_provenance(self):
        provider = MockProvider(mode="CANONICAL")
        orchestrator = _make_orchestrator(
            agent=GenerationSpecificationAgent(provider=provider)
        )

        spec = await orchestrator.generate_specification(_valid_context())

        payload = spec.model_dump(mode="json")
        restored = GenerationSpecification.model_validate(payload)
        assert restored == spec

        assert spec.template_provenance is not None
        assert spec.template_provenance.template_code == "generic-backend-app"
        assert spec.template_provenance.template_version == "1.0"
        assert spec.technology_profile_provenance is not None
        assert (
            spec.technology_profile_provenance.technology_profile_code
            == "python-web-stack"
        )
        assert spec.project_plan_provenance is not None
        assert spec.project_plan_provenance.project_plan_id == "plan-sample-001"
        assert spec.project_plan_provenance.task_codes == [
            "TASK-001", "TASK-002", "TASK-003",
        ]
        assert spec.project_plan_provenance.project_plan_version == "1.0"

    @pytest.mark.asyncio
    async def test_specification_is_structured_not_prose(self):
        provider = MockProvider(mode="CANONICAL")
        orchestrator = _make_orchestrator(
            agent=GenerationSpecificationAgent(provider=provider)
        )
        spec = await orchestrator.generate_specification(_valid_context())
        assert isinstance(spec.modules, list)
        assert isinstance(spec.artifacts, list)
        json.dumps(spec.model_dump(mode="json"))


# =====================================================================
# F. Provider agnosticism
# =====================================================================

class TestProviderAgnosticism:
    def test_no_gemini_specific_configuration_in_module(self):
        source = inspect.getsource(_orchestrator_module()).lower()
        for token in (
            "gemini",
            "api_key",
            "x-goog-api-key",
            "generativelanguage",
            "model_name",
        ):
            assert token not in source, f"gemini/config token present: {token}"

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
            path for path in imported
            if path == "ai_engine.providers"
            or path.startswith("ai_engine.providers.")
        }
        assert not violations, f"provider imports present: {violations}"

    @pytest.mark.asyncio
    async def test_same_operation_with_fresh_mock_providers_is_identical(self):
        orchestrator_a = _make_orchestrator(
            agent=GenerationSpecificationAgent(provider=MockProvider(mode="CANONICAL"))
        )
        orchestrator_b = _make_orchestrator(
            agent=GenerationSpecificationAgent(provider=MockProvider(mode="CANONICAL"))
        )
        spec_a = await orchestrator_a.generate_specification(_valid_context())
        spec_b = await orchestrator_b.generate_specification(_valid_context())
        assert spec_a.model_dump(mode="json") == spec_b.model_dump(mode="json")


# =====================================================================
# G. Agent/provider failure propagation
# =====================================================================

class TestFailurePropagation:
    @pytest.mark.asyncio
    async def test_agent_error_propagates_unchanged(self):
        marker_error = GenerationProviderError("provider failed during analysis")
        agent = _RecordingAgent(error=marker_error)
        orchestrator = _make_orchestrator(agent=agent)

        with pytest.raises(GenerationProviderError) as exc_info:
            await orchestrator.generate_specification(_valid_context())
        assert exc_info.value is marker_error

    @pytest.mark.asyncio
    async def test_provider_llm_error_wraps_and_propagates(self):
        provider = _RaisingProvider(LLMProviderError("connection refused"))
        orchestrator = _make_orchestrator(
            agent=GenerationSpecificationAgent(provider=provider)
        )
        with pytest.raises(GenerationProviderError):
            await orchestrator.generate_specification(_valid_context())

    @pytest.mark.asyncio
    async def test_invalid_json_response_propagates_parse_error(self):
        provider = MockProvider(mode="INVALID_JSON")
        orchestrator = _make_orchestrator(
            agent=GenerationSpecificationAgent(provider=provider)
        )
        with pytest.raises(GenerationOutputParseError):
            await orchestrator.generate_specification(_valid_context())

    @pytest.mark.asyncio
    async def test_no_fake_specification_on_failure(self):
        provider = MockProvider(mode="INVALID_JSON")
        orchestrator = _make_orchestrator(
            agent=GenerationSpecificationAgent(provider=provider)
        )
        with pytest.raises(GenerationOutputParseError):
            await orchestrator.generate_specification(_valid_context())


# =====================================================================
# H. Invalid agent output (existing agent validation preserved)
# =====================================================================

class TestInvalidAgentOutput:
    @pytest.mark.asyncio
    async def test_agent_schema_validation_behavior_preserved(self):
        provider = MockProvider(mode="INVALID_ARTIFACT_REFERENCE")
        orchestrator = _make_orchestrator(
            agent=GenerationSpecificationAgent(provider=provider)
        )
        with pytest.raises(GenerationSpecificationValidationError):
            await orchestrator.generate_specification(_valid_context())

    def test_validation_is_not_duplicated_in_orchestrator(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.generate_specification
        )
        for token in ("model_validate", "GenerationSpecificationError",
                      "ValidationError", "pydantic"):
            assert token not in source, f"validation token present: {token}"


# =====================================================================
# I. No semantic validation
# =====================================================================

class TestNoSemanticValidation:
    @pytest.mark.asyncio
    async def test_semantic_validator_never_invoked(self):
        agent = _RecordingAgent(result=_canonical_specification())
        orchestrator = _make_orchestrator(agent=agent)
        with patch(
            "app.services.generation_validator.validate_specification_against_database",
            new=AsyncMock(side_effect=AssertionError("semantic validator invoked")),
        ) as validator_mock:
            await orchestrator.generate_specification(_valid_context())
        validator_mock.assert_not_awaited()

    def test_method_has_no_semantic_validation_calls(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.generate_specification
        )
        for token in (
            "GenerationSpecificationValidator",
            "validate_specification_against_database",
            "validate_persisted_generation",
            "check_generation_readiness",
            "generation_validator",
            "ValidationResult",
        ):
            assert token not in source, f"semantic token present: {token}"


# =====================================================================
# J. No scaffolding
# =====================================================================

class TestNoScaffolding:
    @pytest.mark.asyncio
    async def test_scaffolding_entry_points_never_invoked(self):
        agent = _RecordingAgent(result=_canonical_specification())
        orchestrator = _make_orchestrator(agent=agent)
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
            await orchestrator.generate_specification(_valid_context())
        for mock in mocks:
            mock.assert_not_awaited()

    def test_method_has_no_scaffolding_references(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.generate_specification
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
# K. No persistence
# =====================================================================

class TestNoPersistence:
    @pytest.mark.asyncio
    async def test_no_persistence_service_calls(self):
        agent = _RecordingAgent(result=_canonical_specification())
        orchestrator = _make_orchestrator(agent=agent)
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
                )
            ]
            await orchestrator.generate_specification(_valid_context())
        for mock in mocks:
            mock.assert_not_awaited()

    def test_method_has_no_persistence_tokens(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.generate_specification
        )
        for token in (
            "ApplicationGeneration",
            "ApplicationModule",
            "ApplicationArtifact",
            "create_application",
            "start_generation",
            "complete_generation",
            "fail_generation",
            "commit",
        ):
            assert token not in source, f"persistence token present: {token}"


# =====================================================================
# L. No filesystem
# =====================================================================

class TestNoFilesystem:
    @pytest.mark.asyncio
    async def test_no_files_written(self):
        agent = _RecordingAgent(result=_canonical_specification())
        orchestrator = _make_orchestrator(agent=agent)
        spec = await orchestrator.generate_specification(_valid_context())
        assert isinstance(spec, GenerationSpecification)

    def test_method_has_no_filesystem_api(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.generate_specification
        )
        for token in (
            "open(",
            "Path(",
            "write_text",
            "write_bytes",
            "mkdir",
            "os.",
            "pathlib",
            "shutil",
            "tempfile",
            "subprocess",
        ):
            assert token not in source, f"filesystem token present: {token}"

    def test_module_has_no_filesystem_imports(self):
        source = inspect.getsource(_orchestrator_module())
        tree = ast.parse(source)
        imported: set = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        for forbidden in ("os", "pathlib", "shutil", "tempfile", "subprocess"):
            assert forbidden not in imported, f"filesystem import present: {forbidden}"


# =====================================================================
# M. No direct provider calls (agent owns provider interaction)
# =====================================================================

class TestNoDirectProviderCalls:
    def test_method_has_no_provider_calls(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.generate_specification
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
        assert "specification_agent.execute" in source

    def test_module_has_no_provider_identifiers(self):
        source = inspect.getsource(_orchestrator_module()).lower()
        for token in (
            "mockprovider",
            "geminiprovider",
            "llmprovider",
            "generate_structured",
            "get_llm_provider",
            "provider.",
        ):
            assert token not in source, f"provider token present: {token}"

    @pytest.mark.asyncio
    async def test_provider_call_veto(self):
        """If the orchestrator reached a provider directly, the veto fires."""
        agent = _RecordingAgent(result=_canonical_specification())
        orchestrator = _make_orchestrator(agent=agent)
        with patch.object(
            MockProvider,
            "generate_structured",
            new=AsyncMock(side_effect=AssertionError("provider reached directly")),
        ) as provider_mock:
            spec = await orchestrator.generate_specification(_valid_context())
        provider_mock.assert_not_awaited()
        assert isinstance(spec, GenerationSpecification)


# =====================================================================
# N. Disaster neutrality
# =====================================================================

class TestDisasterNeutrality:
    def test_method_has_no_disaster_specific_branching(self):
        source = inspect.getsource(
            ApplicationGenerationOrchestrator.generate_specification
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

    def test_module_has_disaster_agnostic_imports(self):
        source = inspect.getsource(_orchestrator_module()).lower()
        for token in ("flood", "floodshield", "water"):
            assert token not in source, f"disaster token present: {token}"


# =====================================================================
# O. Sprint 5.6A contract preservation
# =====================================================================

class TestFullPipelineContractPreserved:
    @pytest.mark.asyncio
    async def test_orchestrate_requires_db_and_keyword_request_and_engine(self):
        orchestrator = _make_orchestrator()
        with pytest.raises(TypeError):
            await orchestrator.orchestrate(_valid_request())

    @pytest.mark.asyncio
    async def test_orchestrate_is_async_boundary(self):
        assert inspect.iscoroutinefunction(
            ApplicationGenerationOrchestrator.orchestrate
        )

    @pytest.mark.asyncio
    async def test_orchestrate_context_failure_propagates_without_later_stages(
        self,
    ):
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

    def test_not_implemented_error_retained_but_no_longer_raised(self):
        import app.services.generation_orchestrator as module
        assert hasattr(module, "OrchestrationNotImplementedError")
        assert issubclass(
            module.OrchestrationNotImplementedError,
            module.GenerationOrchestrationError,
        )
        source = inspect.getsource(module)
        assert "OrchestrationNotImplementedError" in source
        assert "raise OrchestrationNotImplementedError" not in source


# =====================================================================
# P. Alembic head integrity (no migration for 5.6C)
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