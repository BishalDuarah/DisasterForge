"""
Sprint 5.3B — Generation Specification Agent Test Suite.

Tests the GenerationSpecificationAgent (AI reasoning layer) that transforms
approved source snapshots into a validated Sprint 5.3A GenerationSpecification.

No database, no filesystem, no network, no Gemini. All provider-backed tests
use deterministic fake/mock providers implementing the generic LLMProvider
interface.

Covers:
  1.  Valid input accepted via MockProvider.
  2.  Empty requirements snapshot rejected (InvalidGenerationInput).
  3.  Missing architecture snapshot rejected at construction.
  4.  Missing project-plan snapshot rejected at construction.
  5.  Missing template snapshot rejected at construction.
  6.  Missing technology profile snapshot rejected at construction.
  7.  Malformed requirement snapshot rejected.
  8.  Provider invoked exactly once on valid input.
  9.  Provider LLM error converted to GenerationProviderError.
  10. Malformed (non-JSON) provider output handled as parse error.
  11. Schema-invalid provider output handled as validation error.
  12. Schema-validation is actually applied (duplicate modules).
  13. Valid provider response becomes a GenerationSpecification.
  14. Agent/version/prompt-version populated.
  15. Metadata returned correctly.
  16. Requirement mappings preserved.
  17. Architecture mappings preserved.
  18. Task mappings preserved.
  19. No fabricated source references (validate_output).
  20. Artifact dependencies preserved.
  21. External dependencies preserved.
  22. Executable install commands rejected at execute.
  23. Executable install commands rejected by validate_output.
  24. Template provenance preserved.
  25. Configuration is not duplicated into the output.
  26. Secret-looking configuration rejected (agent-level).
  27. Secret-looking configuration rejected (schema/construction-level).
  28. Provider errors do not leak secrets.
  29. Determinism: same input + mock response yields equivalent specifications.
  30. Agent works through the generic LLMProvider abstraction.
  31. No direct Gemini import inside the agent.
"""
import inspect
import json
import uuid

import pytest

from app.schemas.generation_specification import (
    ApplicationMetadata,
    ArtifactDependency,
    ArtifactSpecification,
    ExternalPackageDependency,
    GenerationSpecification,
    ModuleSpecification,
    TemplateProvenance,
    TechnologyProfileProvenance,
)
from ai_engine.agents.base import BaseAgent
from ai_engine.agents.generation import (
    GENERATION_SPECIFICATION_PROMPT_VERSION,
    GENERATION_SPECIFICATION_SYSTEM_PROMPT,
    ArchitectureSnapshot,
    ArchitectureComponentSnapshot,
    ArchitectureDataEntitySnapshot,
    ArchitectureApiSnapshot,
    ArchitectureDecisionSnapshot,
    ArchitectureRelationshipSnapshot,
    GenerationOutputParseError,
    GenerationProviderError,
    GenerationSpecificationAgent,
    GenerationSpecificationInput,
    GenerationSpecificationValidationError,
    InvalidGenerationInput,
    PlanArchitectureMappingSnapshot,
    PlanDependencySnapshot,
    PlanEpicSnapshot,
    PlanMilestoneSnapshot,
    PlanRequirementMappingSnapshot,
    PlanTaskSnapshot,
    ProjectContextSnapshot,
    ProjectPlanSnapshot,
    RequirementSnapshot,
    TechnologyProfileSnapshot,
    TemplateSnapshot,
)
from ai_engine.providers.base import LLMProvider, LLMProviderError
from ai_engine.providers.mock import MockProvider


# ---------------------------------------------------------------------------
# Fake providers (deterministic, provider-independent)
# ---------------------------------------------------------------------------

class CountingFakeProvider(LLMProvider):
    """Delegates to MockProvider but counts invocations."""

    def __init__(self, delegate=None):
        self.delegate = delegate or MockProvider()
        self.calls = 0
        self.last_system_instruction = None
        self.last_user_prompt = None
        self.last_response_schema = None

    async def generate_structured(self, system_instruction, user_prompt, response_schema):
        self.calls += 1
        self.last_system_instruction = system_instruction
        self.last_user_prompt = user_prompt
        self.last_response_schema = response_schema
        return await self.delegate.generate_structured(
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            response_schema=response_schema,
        )


class DictFakeProvider(LLMProvider):
    """Returns a fixed dictionary (optionally with a side effect)."""

    def __init__(self, payload=None, raise_error=None):
        self.payload = payload
        self.raise_error = raise_error
        self.calls = 0

    async def generate_structured(self, system_instruction, user_prompt, response_schema):
        self.calls += 1
        if self.raise_error is not None:
            raise self.raise_error
        return self.payload


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _build_valid_input(user_request="Generate the application."):
    """Build a deterministic valid GenerationSpecificationInput whose codes
    align with the MockProvider GenerationSpecification response."""
    return GenerationSpecificationInput(
        project=ProjectContextSnapshot(
            project_id="proj-001",
            project_name="Rescue Coordination",
            project_description="Web application for coordinating rescue operations.",
            disaster_type="emergency",
        ),
        requirements=[
            RequirementSnapshot(
                id="r-001",
                requirement_code="FR-001",
                title="Incident Reporting",
                description="Citizens can report incidents through the application.",
                requirement_type="FUNCTIONAL",
                priority="CRITICAL",
            ),
            RequirementSnapshot(
                id="r-002",
                requirement_code="FR-002",
                title="Resource Coordination",
                description="Coordinators allocate resources to incidents.",
                requirement_type="FUNCTIONAL",
                priority="HIGH",
            ),
        ],
        architecture=ArchitectureSnapshot(
            architecture_id="arch-001",
            version=1,
            architecture_style="MODULAR_MONOLITH",
            title="Rescue Coordination Architecture",
            description="Modular monolith with an API layer and a data layer.",
            components=[
                ArchitectureComponentSnapshot(
                    component_code="CMP-001",
                    name="Public API",
                    component_type="BACKEND",
                    description="HTTP entry point for clients.",
                    responsibilities=["Routing", "Validation"],
                    technology="generic api runtime",
                ),
                ArchitectureComponentSnapshot(
                    component_code="CMP-002",
                    name="Coordination Service",
                    component_type="SERVICE",
                    description="Business logic for incident coordination.",
                    responsibilities=["Orchestration"],
                    technology="generic service runtime",
                ),
            ],
            component_relationships=[
                ArchitectureRelationshipSnapshot(
                    source_component_code="CMP-001",
                    target_component_code="CMP-002",
                    relationship_type="CALLS",
                    description="API layer calls coordination service.",
                )
            ],
            data_entities=[
                ArchitectureDataEntitySnapshot(
                    entity_code="ENT-001",
                    name="Incident",
                    description="A reported incident.",
                    attributes={"id": "string", "status": "string"},
                )
            ],
            apis=[
                ArchitectureApiSnapshot(
                    api_code="API-001",
                    name="Submit Incident",
                    method="POST",
                    path="/api/v1/incidents",
                    description="Creates a new incident.",
                    authentication_required=False,
                )
            ],
            architecture_decisions=[
                ArchitectureDecisionSnapshot(
                    decision_code="ADR-001",
                    title="Modular monolith",
                    context="Small team, fast delivery.",
                    decision="Use a modular monolith.",
                    rationale="Simplifies deployment.",
                    alternatives="Microservices",
                    consequences="Scaling is vertical.",
                )
            ],
        ),
        project_plan=ProjectPlanSnapshot(
            plan_id="plan-2024-001",
            plan_version="1.0",
            title="Rescue Coordination Implementation Plan",
            description="Implementation plan for the rescue coordination application.",
            milestones=[
                PlanMilestoneSnapshot(
                    code="M-001",
                    name="Foundation",
                    description="Project foundation.",
                    order_index=1,
                )
            ],
            epics=[
                PlanEpicSnapshot(
                    code="EPIC-001",
                    name="Core Application",
                    description="Core feature epic.",
                    priority="HIGH",
                    milestone_code="M-001",
                    order_index=1,
                )
            ],
            tasks=[
                PlanTaskSnapshot(
                    code="TASK-001",
                    title="Incident API",
                    description="Implement incident submission endpoints.",
                    task_type="API",
                    priority="HIGH",
                    epic_code="EPIC-001",
                    parent_task_code=None,
                    estimated_effort=12.0,
                    effort_unit="HOURS",
                    order_index=1,
                ),
                PlanTaskSnapshot(
                    code="TASK-002",
                    title="Data layer",
                    description="Implement persistence for incidents.",
                    task_type="DATABASE",
                    priority="HIGH",
                    epic_code="EPIC-001",
                    parent_task_code=None,
                    estimated_effort=8.0,
                    effort_unit="HOURS",
                    order_index=2,
                ),
            ],
            dependencies=[
                PlanDependencySnapshot(
                    predecessor_task_code="TASK-001",
                    successor_task_code="TASK-002",
                    dependency_type="BLOCKS",
                    description="API depends on the persistence layer.",
                )
            ],
            requirement_mappings=[
                PlanRequirementMappingSnapshot(
                    requirement_code="FR-001",
                    milestone_codes=["M-001"],
                    epic_codes=["EPIC-001"],
                    task_codes=["TASK-001", "TASK-002"],
                )
            ],
            architecture_mappings=[
                PlanArchitectureMappingSnapshot(
                    task_code="TASK-001",
                    component_codes=["CMP-001", "CMP-002"],
                    api_codes=["API-001"],
                    data_entity_codes=["ENT-001"],
                )
            ],
        ),
        template=TemplateSnapshot(
            template_code="rescue-coordination-webapp",
            template_version="1.0",
            name="Rescue Coordination Webapp",
            description="Web application template for rescue coordination systems.",
            configuration={
                "structure": {"layout": "UNIQUE_STRUCTURE_TOKEN"},
                "sections": ["api", "data"],
            },
        ),
        technology_profile=TechnologyProfileSnapshot(
            technology_profile_code="python-http-api-stack",
            technology_profile_version="1.0",
            name="Python HTTP API Stack",
            description="Generic HTTP API technology profile.",
            configuration={
                "backend": {"language": "UNIQUE_RUNTIME_TOKEN"},
                "api_style": "json",
            },
        ),
        user_request=user_request,
    )


def _mock_payload():
    """Return the deterministic MockProvider generation payload as a dict."""
    return {
        "schema_version": "1.0",
        "application": {
            "name": "Rescue Coordination Application",
            "description": "A web application for coordinating rescue operations.",
            "code": "rescue-coordination",
            "version": "1.0",
        },
        "modules": [
            ModuleSpecification(
                code="api",
                name="Public API",
                description="HTTP interface for incident reporting.",
                module_type="BACKEND",
            ),
            ModuleSpecification(
                code="data",
                name="Data Layer",
                description="Persistence for incidents and resources.",
                module_type="BACKEND",
            ),
        ],
        "artifacts": [
            ArtifactSpecification(
                code="app_entry",
                path="api/main.py",
                artifact_type="SOURCE",
                module_code="api",
                language="python",
            ),
            ArtifactSpecification(
                code="reporting_service",
                path="api/services/reporting.py",
                artifact_type="SOURCE",
                module_code="api",
                language="python",
                dependencies=[
                    ArtifactDependency(
                        source_artifact_code="reporting_service",
                        target_artifact_code="incident_store",
                        dependency_type="IMPORT",
                    )
                ],
            ),
            ArtifactSpecification(
                code="incident_store",
                path="data/repositories/incident_store.py",
                artifact_type="SOURCE",
                module_code="data",
                language="python",
            ),
        ],
        "external_dependencies": [
            ExternalPackageDependency(name="web_app_framework", ecosystem="pypi"),
            ExternalPackageDependency(name="http_client", ecosystem="pypi"),
        ],
        "traceability": {
            "requirement_codes": ["FR-001"],
            "architecture_component_codes": ["CMP-001"],
            "architecture_data_entity_codes": ["ENT-001"],
            "task_codes": ["TASK-001"],
        },
        "template_provenance": TemplateProvenance(
            template_code="rescue-coordination-webapp", template_version="1.0"
        ),
        "technology_profile_provenance": TechnologyProfileProvenance(
            technology_profile_code="python-http-api-stack",
            technology_profile_version="1.0",
        ),
    }


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_provider():
    return MockProvider()


@pytest.fixture
def agent(mock_provider):
    return GenerationSpecificationAgent(provider=mock_provider)


@pytest.fixture
def valid_input():
    return _build_valid_input()


# ===========================================================================
# Input safety
# ===========================================================================

class TestInputSafety:
    """Valid input accepted; missing/malformed source context rejected."""

    @pytest.mark.asyncio
    async def test_valid_input_accepted(self, agent, valid_input):
        result = await agent.execute(valid_input)
        assert isinstance(result, GenerationSpecification)

    @pytest.mark.asyncio
    async def test_missing_requirements_rejected(self, agent, valid_input):
        bad = valid_input.model_copy(deep=True)
        bad.requirements = []
        with pytest.raises(InvalidGenerationInput):
            await agent.execute(bad)

    def test_missing_architecture_rejected(self, valid_input):
        data = valid_input.model_dump(mode="json")
        del data["architecture"]
        with pytest.raises(Exception):
            GenerationSpecificationInput.model_validate(data)

    def test_missing_project_plan_rejected(self, valid_input):
        data = valid_input.model_dump(mode="json")
        del data["project_plan"]
        with pytest.raises(Exception):
            GenerationSpecificationInput.model_validate(data)

    def test_missing_template_rejected(self, valid_input):
        data = valid_input.model_dump(mode="json")
        del data["template"]
        with pytest.raises(Exception):
            GenerationSpecificationInput.model_validate(data)

    def test_missing_technology_profile_rejected(self, valid_input):
        data = valid_input.model_dump(mode="json")
        del data["technology_profile"]
        with pytest.raises(Exception):
            GenerationSpecificationInput.model_validate(data)

    def test_malformed_requirement_snapshot_rejected(self, valid_input):
        data = valid_input.model_dump(mode="json")
        data["requirements"] = [{"requirement_code": "FR-001", "title": "No id"}]
        with pytest.raises(Exception):
            GenerationSpecificationInput.model_validate(data)

    @pytest.mark.asyncio
    async def test_empty_project_name_rejected(self, agent, valid_input):
        bad = valid_input.model_copy(deep=True)
        bad.project.project_name = "   "
        with pytest.raises(InvalidGenerationInput):
            await agent.execute(bad)


# ===========================================================================
# Provider interaction
# ===========================================================================

class TestProviderInteraction:
    """Provider invocation, error conversion, parsing, validation."""

    @pytest.mark.asyncio
    async def test_provider_invoked_exactly_once(self, valid_input):
        provider = CountingFakeProvider()
        agent = GenerationSpecificationAgent(provider=provider)
        await agent.execute(valid_input)
        assert provider.calls == 1

    @pytest.mark.asyncio
    async def test_provider_error_converted_to_agent_error(self, valid_input):
        provider = DictFakeProvider(raise_error=LLMProviderError("boom"))
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationProviderError):
            await agent.execute(valid_input)

    @pytest.mark.asyncio
    async def test_malformed_json_handled(self, valid_input):
        provider = DictFakeProvider(payload="this is not json")
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationOutputParseError):
            await agent.execute(valid_input)

    @pytest.mark.asyncio
    async def test_non_object_response_handled(self, valid_input):
        provider = DictFakeProvider(payload=["not", "an", "object"])
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationOutputParseError):
            await agent.execute(valid_input)

    @pytest.mark.asyncio
    async def test_invalid_specification_handled(self, valid_input):
        invalid = _mock_payload()
        invalid.pop("application", None)
        provider = DictFakeProvider(payload=invalid)
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationSpecificationValidationError):
            await agent.execute(valid_input)

    @pytest.mark.asyncio
    async def test_schema_validation_actually_applied(self, valid_input):
        payload = json.loads(_mock_payload_json())
        payload["modules"] = [
            {"code": "api", "name": "API One", "module_type": "BACKEND"},
            {"code": "api", "name": "API Two", "module_type": "BACKEND"},
        ]
        payload["artifacts"] = []
        provider = DictFakeProvider(payload=payload)
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationSpecificationValidationError):
            await agent.execute(valid_input)


def _mock_payload_json() -> str:
    """Serialize a schema-valid mock specification to JSON for reshuffling."""
    spec = GenerationSpecification(
        schema_version="1.0",
        application=ApplicationMetadata(
            name="Rescue Coordination Application",
            description="A web application for coordinating rescue operations.",
            code="rescue-coordination",
            version="1.0",
        ),
        modules=[
            ModuleSpecification(code="api", name="Public API", description="API layer.", module_type="BACKEND"),
            ModuleSpecification(code="data", name="Data Layer", description="Data layer.", module_type="BACKEND"),
        ],
        artifacts=[
            ArtifactSpecification(
                code="app_entry", path="api/main.py", artifact_type="SOURCE",
                module_code="api", language="python",
            ),
        ],
        external_dependencies=[
            ExternalPackageDependency(name="web_app_framework", ecosystem="pypi"),
        ],
        traceability={
            "requirement_codes": ["FR-001"],
            "architecture_component_codes": ["CMP-001"],
            "task_codes": ["TASK-001"],
        },
        template_provenance=TemplateProvenance(
            template_code="rescue-coordination-webapp", template_version="1.0"
        ),
        technology_profile_provenance=TechnologyProfileProvenance(
            technology_profile_code="python-http-api-stack",
            technology_profile_version="1.0",
        ),
    )
    return spec.model_dump_json()


# ===========================================================================
# Output
# ===========================================================================

class TestOutput:
    """Valid output handling and metadata."""

    @pytest.mark.asyncio
    async def test_valid_provider_response_becomes_specification(
        self, agent, valid_input
    ):
        result = await agent.execute(valid_input)
        assert isinstance(result, GenerationSpecification)
        assert result.application.code == "rescue-coordination"
        assert len(result.modules) == 2
        assert len(result.artifacts) >= 4

    @pytest.mark.asyncio
    async def test_versioning_populated(self, agent):
        assert agent.agent_version == "generation-specification-v1"
        assert agent.prompt_version == "1.0"
        assert agent.prompt_version == GENERATION_SPECIFICATION_PROMPT_VERSION
        assert isinstance(agent, BaseAgent)

    @pytest.mark.asyncio
    async def test_metadata_populated(self, agent, valid_input):
        result = await agent.execute(valid_input)
        meta = result.__dict__.get("_metadata", {})
        assert meta.get("agent_type") == agent.identity.name
        assert meta.get("agent_version") == "generation-specification-v1"
        assert meta.get("prompt_version") == "1.0"
        assert meta.get("provider") == "MockProvider"
        assert meta.get("model") == "mock-model"
        assert meta.get("model_provider") == "mock"
        assert isinstance(meta.get("latency_ms"), int)
        assert meta.get("input_tokens") is not None
        assert meta.get("output_tokens") is not None
        assert meta.get("total_tokens") is not None


# ===========================================================================
# Traceability
# ===========================================================================

class TestTraceability:
    """Requirement/architecture/task mappings preserved; no fabrication."""

    @pytest.mark.asyncio
    async def test_requirement_mappings_preserved(self, agent, valid_input):
        result = await agent.execute(valid_input)
        codes = set(result.traceability.requirement_codes or [])
        for module in result.modules:
            codes.update(module.traceability.requirement_codes or [])
        for artifact in result.artifacts:
            codes.update(artifact.traceability.requirement_codes or [])
        assert "FR-001" in codes
        assert codes.issubset({"FR-001", "FR-002"})

    @pytest.mark.asyncio
    async def test_architecture_mappings_preserved(self, agent, valid_input):
        result = await agent.execute(valid_input)
        component_codes = set(result.traceability.architecture_component_codes or [])
        api_codes = set(result.traceability.architecture_api_codes or [])
        entity_codes = set(result.traceability.architecture_data_entity_codes or [])
        for artifact in result.artifacts:
            component_codes.update(artifact.traceability.architecture_component_codes or [])
            api_codes.update(artifact.traceability.architecture_api_codes or [])
            entity_codes.update(artifact.traceability.architecture_data_entity_codes or [])
        assert component_codes.issubset({"CMP-001", "CMP-002"})
        assert api_codes.issubset({"API-001"})
        assert entity_codes.issubset({"ENT-001"})

    @pytest.mark.asyncio
    async def test_task_mappings_preserved(self, agent, valid_input):
        result = await agent.execute(valid_input)
        task_codes = set(result.traceability.task_codes or [])
        if result.project_plan_provenance:
            task_codes.update(result.project_plan_provenance.task_codes or [])
        assert task_codes.issubset({"TASK-001", "TASK-002"})
        assert "TASK-001" in task_codes or "TASK-002" in task_codes

    @pytest.mark.asyncio
    async def test_no_fabricated_source_references(self, agent, valid_input):
        result = await agent.execute(valid_input)
        assert await agent.validate_output(result, {"input": valid_input}) is True

    @pytest.mark.asyncio
    async def test_fabricated_references_rejected(self, agent, valid_input):
        spec = GenerationSpecification.model_validate(json.loads(_mock_payload_json()))
        spec.traceability.requirement_codes = ["FR-999", "FR-001"]
        assert await agent.validate_output(spec, {"input": valid_input}) is False


# ===========================================================================
# Dependencies
# ===========================================================================

class TestDependencies:
    """Internal/external dependencies preserved; executables rejected."""

    @pytest.mark.asyncio
    async def test_artifact_dependencies_preserved(self, agent, valid_input):
        result = await agent.execute(valid_input)
        deps = []
        for artifact in result.artifacts:
            deps.extend(artifact.dependencies or [])
        assert len(deps) >= 1
        assert all(d.source_artifact_code in {a.code for a in result.artifacts} for d in deps)

    @pytest.mark.asyncio
    async def test_external_dependencies_preserved(self, agent, valid_input):
        result = await agent.execute(valid_input)
        assert len(result.external_dependencies or []) >= 2
        assert all(d.name for d in result.external_dependencies)

    @pytest.mark.asyncio
    async def test_executable_install_command_rejected_at_execute(
        self, agent, valid_input
    ):
        payload = json.loads(_mock_payload_json())
        payload["external_dependencies"] = [
            {"name": "pip install django", "ecosystem": "shell"}
        ]
        provider = DictFakeProvider(payload=payload)
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationSpecificationValidationError):
            await agent.execute(valid_input)

    @pytest.mark.asyncio
    async def test_executable_command_rejected_by_validate_output(
        self, agent, valid_input
    ):
        spec = GenerationSpecification.model_validate(json.loads(_mock_payload_json()))
        spec.external_dependencies = [
            ExternalPackageDependency(name="npm install react", ecosystem="shell")
        ]
        assert await agent.validate_output(spec, {"input": valid_input}) is False


# ===========================================================================
# Template / profile provenance
# ===========================================================================

class TestTemplateProfile:
    """Provenance preserved; configuration not duplicated."""

    @pytest.mark.asyncio
    async def test_template_provenance_preserved(self, agent, valid_input):
        result = await agent.execute(valid_input)
        assert result.template_provenance is not None
        assert result.template_provenance.template_code == "rescue-coordination-webapp"
        assert result.template_provenance.template_version == "1.0"
        assert result.technology_profile_provenance is not None
        assert result.technology_profile_provenance.technology_profile_code == "python-http-api-stack"

    @pytest.mark.asyncio
    async def test_configuration_not_duplicated_into_output(self, agent, valid_input):
        result = await agent.execute(valid_input)
        dumped = json.dumps(result.model_dump(mode="json"))
        assert "UNIQUE_STRUCTURE_TOKEN" not in dumped
        assert "UNIQUE_RUNTIME_TOKEN" not in dumped


# ===========================================================================
# Security
# ===========================================================================

class TestSecurity:
    """Secret protection and safe provider-error wrapping."""

    @pytest.mark.asyncio
    async def test_secret_looking_template_configuration_rejected(
        self, agent, valid_input
    ):
        bad = valid_input.model_copy(deep=True)
        bad.template.configuration = {"api_key": "sk-12345"}
        with pytest.raises(InvalidGenerationInput):
            await agent.execute(bad)

    @pytest.mark.asyncio
    async def test_secret_looking_profile_configuration_rejected(
        self, agent, valid_input
    ):
        bad = valid_input.model_copy(deep=True)
        bad.technology_profile.configuration = {"database": {"password": "hunter2"}}
        with pytest.raises(InvalidGenerationInput):
            await agent.execute(bad)

    def test_secret_configuration_rejected_at_construction(self):
        with pytest.raises(Exception):
            TemplateSnapshot(
                template_code="tpl", template_version="1.0", name="Tpl",
                configuration={"token": "abc"},
            )
        with pytest.raises(Exception):
            TechnologyProfileSnapshot(
                technology_profile_code="profile", technology_profile_version="1.0",
                name="Profile", configuration={"credentials": {"x": "y"}},
            )

    @pytest.mark.asyncio
    async def test_provider_errors_do_not_leak_secrets(self, valid_input):
        provider = DictFakeProvider(
            raise_error=LLMProviderError(
                "Connection refused; api_key=SUPER_SECRET_VALUE123 header=Bearer X"
            )
        )
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationProviderError) as exc_info:
            await agent.execute(valid_input)
        message = str(exc_info.value)
        assert "SUPER_SECRET_VALUE123" not in message
        assert "Bearer" not in message


# ===========================================================================
# Determinism
# ===========================================================================

class TestDeterminism:
    """Same input + same mock response => equivalent specification."""

    @pytest.mark.asyncio
    async def test_same_input_mock_produces_equivalent_spec(self, valid_input):
        agent_a = GenerationSpecificationAgent(provider=MockProvider())
        agent_b = GenerationSpecificationAgent(provider=MockProvider())
        spec_a = await agent_a.execute(valid_input)
        spec_b = await agent_b.execute(valid_input)
        assert spec_a.model_dump(mode="json") == spec_b.model_dump(mode="json")


# ===========================================================================
# Provider abstraction
# ===========================================================================

class TestProviderAbstraction:
    """Agent works with a generic LLMProvider; no Gemini coupling."""

    @pytest.mark.asyncio
    async def test_works_with_generic_llm_provider(self, valid_input):
        provider = CountingFakeProvider()
        agent = GenerationSpecificationAgent(provider=provider)
        assert isinstance(provider, LLMProvider)
        assert isinstance(agent.provider, LLMProvider)
        result = await agent.execute(valid_input)
        assert isinstance(result, GenerationSpecification)

    def test_no_direct_gemini_import(self):
        from ai_engine.agents import generation as generation_module

        source = inspect.getsource(generation_module)
        assert "gemini" not in source.lower()
        assert "httpx" not in source.lower()

    def test_prompt_contains_structured_json_rule(self):
        assert "structured json only" in GENERATION_SPECIFICATION_SYSTEM_PROMPT.lower()
        # Executable install commands are explicitly prohibited, not produced.
        assert "never produce" in GENERATION_SPECIFICATION_SYSTEM_PROMPT.lower()
        assert "post-install scripts" in GENERATION_SPECIFICATION_SYSTEM_PROMPT.lower()

    @pytest.mark.asyncio
    async def test_provider_metadata_does_not_break_input(self, valid_input):
        provider = CountingFakeProvider()
        agent = GenerationSpecificationAgent(provider=provider)
        await agent.execute(valid_input)
        assert provider.last_response_schema == GenerationSpecification.model_json_schema()
        assert provider.last_user_prompt.startswith("Project Name:")
        assert "Approved Requirements Snapshot" in provider.last_user_prompt