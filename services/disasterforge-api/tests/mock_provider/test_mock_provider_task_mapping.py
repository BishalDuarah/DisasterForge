"""
Sprint 5 — MockProvider Plan-Task-Mapping Traceability Alignment Test Suite.

The approved project plan is the authoritative task-level traceability source.
When the generation context carries the plan's ``requirement_mappings`` and
``architecture_mappings``, the deterministic ``MockProvider`` ``VALID`` path
derives every generated module/artifact requirement/component/API/entity
reference from the codes linked to the task codes that module/artifact
references (deterministic union), instead of keeping canned references to
arbitrary project-wide codes.

Covers:
   A.  TASK-001 alignment: a module referencing TASK-001 receives exactly
       CON-001 and the architecture codes linked to TASK-001 (no arbitrary
       project-wide codes).
   B.  TASK-002 empty mapping: a module referencing the unmapped TASK-002
       keeps empty requirement/component/API/entity lists while retaining the
       task reference.
   C.  Multiple-task union: a module referencing two tasks receives the
       deterministic union of both tasks' mapping tables.
   D.  No fabricated contextual references: an unmapped task does not inherit
       codes merely because they exist elsewhere in the supplied context.
   E.  Legacy fallback: a bare prompt without supplied plan mappings keeps the
       stable legacy canned traceability.
   F.  Provenance regression: project_plan_id/project_plan_version derivation
       from Phase 2 remains intact.
   G.  Validator compatibility: the adapted specification still passes the
       existing GenerationSpecificationValidator and agent output-safety
       validation (rules untouched, not weakened).

No database, filesystem, network, or environment access.
"""
import pytest

from ai_engine.agents.generation import (
    ArchitectureApiSnapshot,
    ArchitectureComponentSnapshot,
    ArchitectureDataEntitySnapshot,
    ArchitectureDecisionSnapshot,
    ArchitectureSnapshot,
    GenerationSpecificationAgent,
    PlanArchitectureMappingSnapshot,
    PlanRequirementMappingSnapshot,
    PlanTaskSnapshot,
    ProjectPlanSnapshot,
    RequirementSnapshot,
)
from ai_engine.providers.mock import MockProvider
from app.schemas.generation_specification import GenerationSpecification
from app.services.generation_validator import (
    ArchitectureValidationContext,
    GenerationSpecificationValidator,
    ProjectPlanValidationContext,
    TechnologyProfileValidationContext,
    TemplateValidationContext,
    ValidationContext,
)
from tests.fixtures.generation_fixtures import SPECIFICATION_INPUT

pytestmark = pytest.mark.hermetic


TASK_001_REQUIREMENTS = ["CON-001"]
TASK_001_COMPONENTS = ["CMP-003", "CMP-005"]
TASK_001_APIS = ["API-002", "API-003", "API-004"]
TASK_001_ENTITIES = ["ENT-001", "ENT-002", "ENT-003", "ENT-004", "ENT-005"]

TASK_003_REQUIREMENTS = ["FR-001", "NFR-001"]
TASK_003_COMPONENTS = ["CMP-003", "CMP-005", "CMP-006"]
TASK_003_APIS = ["API-001", "API-002", "API-003", "API-004"]
TASK_003_ENTITIES = ["ENT-001", "ENT-004"]


def _snapshot_input(mappings_scope: str = "all"):
    """GenerationSpecificationInput mirroring the approved Plan v2 task-mapping
    shape: TASK-001 (database) mapped, TASK-002 (auth) unmapped, TASK-003 (SOS
    API) mapped. Every mapping code also exists in the supplied requirements /
    architecture snapshots so the derived references are point-in-context valid.

    ``mappings_scope`` controls which tasks carry mapping tables:
      - "all"      TASK-001 and TASK-003 mapped, TASK-002 empty.
      - "only_002" only TASK-002 mapped (TASK-001 stays unmapped) so tests can
                   prove unmapped tasks receive no context-wide codes.
    """
    inp = SPECIFICATION_INPUT.model_copy(deep=True)
    inp.requirements = [
        RequirementSnapshot(
            id="req-fr1",
            requirement_code="FR-001",
            title="Citizen SOS Submission",
            description="Allows users to submit distress alerts.",
            requirement_type="FUNCTIONAL",
            priority="CRITICAL",
        ),
        RequirementSnapshot(
            id="req-fr2",
            requirement_code="FR-002",
            title="Incident Dispatch Dashboard",
            description="Provides coordinators a dispatch dashboard.",
            requirement_type="FUNCTIONAL",
            priority="HIGH",
        ),
        RequirementSnapshot(
            id="req-nfr1",
            requirement_code="NFR-001",
            title="SOS Transmission Latency",
            description="SOS broadcasts reach dispatchers quickly.",
            requirement_type="NON_FUNCTIONAL",
            priority="HIGH",
        ),
        RequirementSnapshot(
            id="req-con1",
            requirement_code="CON-001",
            title="PostgreSQL 15 Local Storage",
            description="Persist via PostgreSQL 15 conformant tables.",
            requirement_type="CONSTRAINT",
            priority="MEDIUM",
        ),
    ]
    inp.architecture = ArchitectureSnapshot(
        architecture_id="arch-planv2-test",
        version=1,
        architecture_style="MODULAR_MONOLITH",
        title="Approved Architecture (Plan v2 shape)",
        description="Approved modular monolith for emergency response.",
        components=[
            ArchitectureComponentSnapshot(
                component_code="CMP-001",
                name="Citizen Portal",
                component_type="FRONTEND",
                description="User portal for SOS alerts.",
                responsibilities=["SOS submission"],
                technology="react+ts",
            ),
            ArchitectureComponentSnapshot(
                component_code="CMP-002",
                name="API Gateway",
                component_type="BACKEND",
                description="Gateway for client dispatches.",
                responsibilities=["Routing"],
                technology="fastapi",
            ),
            ArchitectureComponentSnapshot(
                component_code="CMP-003",
                name="Emergency Service",
                component_type="SERVICE",
                description="Main business transactions container.",
                responsibilities=["Validate coordinates"],
                technology="python",
            ),
            ArchitectureComponentSnapshot(
                component_code="CMP-004",
                name="Alert Notification Service",
                component_type="NOTIFICATION",
                description="Broadcasts alerts.",
                responsibilities=["Notify"],
                technology="python",
            ),
            ArchitectureComponentSnapshot(
                component_code="CMP-005",
                name="Incident Status Tracker",
                component_type="SERVICE",
                description="Tracks incident status.",
                responsibilities=["Status"],
                technology="python",
            ),
            ArchitectureComponentSnapshot(
                component_code="CMP-006",
                name="Dispatch Coordination Service",
                component_type="SERVICE",
                description="Coordinates dispatch.",
                responsibilities=["Dispatch"],
                technology="python",
            ),
            ArchitectureComponentSnapshot(
                component_code="CMP-007",
                name="SOS Intake Service",
                component_type="BACKEND",
                description="Ingests SOS submissions.",
                responsibilities=["Ingest"],
                technology="python",
            ),
        ],
        data_entities=[
            ArchitectureDataEntitySnapshot(
                entity_code="ENT-001",
                name="EmergencyIncident",
                description="Incident record.",
                attributes={"id": "UUID"},
            ),
            ArchitectureDataEntitySnapshot(
                entity_code="ENT-002",
                name="AlertBroadcast",
                description="Alert broadcast record.",
                attributes={"id": "UUID"},
            ),
            ArchitectureDataEntitySnapshot(
                entity_code="ENT-003",
                name="DispatchStatus",
                description="Dispatch status record.",
                attributes={"id": "UUID"},
            ),
            ArchitectureDataEntitySnapshot(
                entity_code="ENT-004",
                name="ProjectPermission",
                description="Permission record.",
                attributes={"id": "UUID"},
            ),
            ArchitectureDataEntitySnapshot(
                entity_code="ENT-005",
                name="EmergencySubmission",
                description="Submission record.",
                attributes={"id": "UUID"},
            ),
        ],
        apis=[
            ArchitectureApiSnapshot(
                api_code="API-001",
                name="Submit Geolocation SOS",
                method="POST",
                path="/api/v1/incidents/sos",
                description="Submit SOS coordinates.",
                authentication_required=False,
            ),
            ArchitectureApiSnapshot(
                api_code="API-002",
                name="List Incidents",
                method="GET",
                path="/api/v1/incidents",
                description="List incidents.",
                authentication_required=False,
            ),
            ArchitectureApiSnapshot(
                api_code="API-003",
                name="Publish Emergency Alert",
                method="POST",
                path="/api/v1/alerts",
                description="Publish alerts.",
                authentication_required=False,
            ),
            ArchitectureApiSnapshot(
                api_code="API-004",
                name="Get Incident Status",
                method="GET",
                path="/api/v1/incidents/{id}/status",
                description="Get incident status.",
                authentication_required=False,
            ),
            ArchitectureApiSnapshot(
                api_code="API-005",
                name="Dispatch Rescue Team",
                method="POST",
                path="/api/v1/dispatches",
                description="Dispatch a team.",
                authentication_required=False,
            ),
        ],
        architecture_decisions=[
            ArchitectureDecisionSnapshot(
                decision_code="ADR-001",
                title="Modular monolith approach",
                context="Rapid setup.",
                decision="Use modular monolith.",
                rationale="Velocity.",
                alternatives="Microservices",
                consequences="Simpler ops.",
            ),
        ],
    )

    tasks = [
        PlanTaskSnapshot(
            code="TASK-001",
            title="Database schema and Alembic migrations",
            description="Design and apply Alembic migrations.",
            task_type="DATABASE",
            priority="CRITICAL",
            epic_code="EPIC-001",
            parent_task_code=None,
            estimated_effort=8.0,
            effort_unit="HOURS",
            order_index=1,
        ),
        PlanTaskSnapshot(
            code="TASK-002",
            title="Authentication and authorization service",
            description="Implement JWT auth with Argon2id.",
            task_type="SECURITY",
            priority="CRITICAL",
            epic_code="EPIC-001",
            parent_task_code=None,
            estimated_effort=12.0,
            effort_unit="HOURS",
            order_index=2,
        ),
        PlanTaskSnapshot(
            code="TASK-003",
            title="SOS submission API endpoint",
            description="Implement POST /api/v1/incidents/sos.",
            task_type="API",
            priority="CRITICAL",
            epic_code="EPIC-002",
            parent_task_code=None,
            estimated_effort=16.0,
            effort_unit="HOURS",
            order_index=3,
        ),
    ]

    if mappings_scope == "only_002":
        requirement_mappings = [
            PlanRequirementMappingSnapshot(
                requirement_code="FR-002",
                milestone_codes=["M-001"],
                epic_codes=["EPIC-001"],
                task_codes=["TASK-002"],
            )
        ]
        architecture_mappings = [
            PlanArchitectureMappingSnapshot(
                task_code="TASK-002",
                component_codes=["CMP-001"],
                api_codes=["API-002"],
                data_entity_codes=["ENT-002"],
            )
        ]
    else:
        requirement_mappings = [
            PlanRequirementMappingSnapshot(
                requirement_code="CON-001",
                milestone_codes=["M-001"],
                epic_codes=["EPIC-001"],
                task_codes=["TASK-001"],
            ),
            PlanRequirementMappingSnapshot(
                requirement_code="FR-001",
                milestone_codes=["M-002"],
                epic_codes=["EPIC-002"],
                task_codes=["TASK-003"],
            ),
            PlanRequirementMappingSnapshot(
                requirement_code="NFR-001",
                milestone_codes=["M-002"],
                epic_codes=["EPIC-002"],
                task_codes=["TASK-003"],
            ),
        ]
        architecture_mappings = [
            PlanArchitectureMappingSnapshot(
                task_code="TASK-001",
                component_codes=list(TASK_001_COMPONENTS),
                api_codes=list(TASK_001_APIS),
                data_entity_codes=list(TASK_001_ENTITIES),
            ),
            PlanArchitectureMappingSnapshot(
                task_code="TASK-003",
                component_codes=list(TASK_003_COMPONENTS),
                api_codes=list(TASK_003_APIS),
                data_entity_codes=list(TASK_003_ENTITIES),
            ),
        ]

    inp.project_plan = ProjectPlanSnapshot(
        plan_id="plan-v2-test",
        plan_version="1",
        title="Approved Implementation Plan v2",
        description="Approved plan for the emergency response application.",
        tasks=tasks,
        requirement_mappings=requirement_mappings,
        architecture_mappings=architecture_mappings,
    )
    return inp


def _context_prompt(inp):
    """The exact user prompt the GenerationSpecificationAgent builds."""
    return GenerationSpecificationAgent._build_user_prompt(inp)


def _modules_by_code(raw):
    return {m["code"]: m["traceability"] for m in raw["modules"]}


def _validation_context_for(inp):
    """A detached ValidationContext aligned with the supplied generation input."""
    plan = inp.project_plan
    arch = inp.architecture
    return ValidationContext(
        project_id=inp.project.project_id,
        approved_requirement_codes=frozenset(
            r.requirement_code for r in inp.requirements
        ),
        architecture=ArchitectureValidationContext(
            architecture_id=arch.architecture_id,
            version=1,
            status="APPROVED",
            component_codes=frozenset(c.component_code for c in arch.components),
            api_codes=frozenset(a.api_code for a in arch.apis),
            data_entity_codes=frozenset(e.entity_code for e in arch.data_entities),
        ),
        project_plan=ProjectPlanValidationContext(
            plan_id=plan.plan_id,
            version=int(plan.plan_version) if plan.plan_version.isdigit() else 1,
            status="APPROVED",
            task_codes=frozenset(t.code for t in plan.tasks),
        ),
        template=TemplateValidationContext(
            code=inp.template.template_code,
            version=inp.template.template_version,
            status="ACTIVE",
            configuration=inp.template.configuration or {},
        ),
        technology_profile=TechnologyProfileValidationContext(
            code=inp.technology_profile.technology_profile_code,
            version=inp.technology_profile.technology_profile_version,
            status="ACTIVE",
            configuration=inp.technology_profile.configuration or {},
        ),
    )


# ---------------------------------------------------------------------------
# A. TASK-001 alignment
# ---------------------------------------------------------------------------

class TestTask001MappingAlignment:
    @pytest.mark.asyncio
    async def test_module_api_uses_only_task_001_linked_codes(self):
        inp = _snapshot_input()
        raw = await MockProvider().generate_structured(
            "sys",
            _context_prompt(inp),
            GenerationSpecification.model_json_schema(),
        )
        trace = _modules_by_code(raw)["api"]

        assert trace["task_codes"] == ["TASK-001"]
        assert trace["requirement_codes"] == TASK_001_REQUIREMENTS
        assert trace["architecture_component_codes"] == sorted(TASK_001_COMPONENTS)
        assert trace["architecture_api_codes"] == sorted(TASK_001_APIS)
        assert trace["architecture_data_entity_codes"] == sorted(TASK_001_ENTITIES)

    @pytest.mark.asyncio
    async def test_task001_artifact_receives_same_linked_codes(self):
        inp = _snapshot_input()
        raw = await MockProvider().generate_structured(
            "sys",
            _context_prompt(inp),
            GenerationSpecification.model_json_schema(),
        )
        app_entry = next(a for a in raw["artifacts"] if a["code"] == "app_entry")
        trace = app_entry["traceability"]
        assert trace["task_codes"] == ["TASK-001"]
        assert trace["requirement_codes"] == TASK_001_REQUIREMENTS
        assert sorted(trace["architecture_api_codes"]) == sorted(TASK_001_APIS)


# ---------------------------------------------------------------------------
# B. TASK-002 empty mapping
# ---------------------------------------------------------------------------

class TestTask002EmptyMapping:
    @pytest.mark.asyncio
    async def test_module_data_keeps_retains_task_002_with_empty_refs(self):
        inp = _snapshot_input()
        raw = await MockProvider().generate_structured(
            "sys",
            _context_prompt(inp),
            GenerationSpecification.model_json_schema(),
        )
        trace = _modules_by_code(raw)["data"]

        assert trace["task_codes"] == ["TASK-002"]
        assert trace["requirement_codes"] == []
        assert trace["architecture_component_codes"] == []
        assert trace["architecture_api_codes"] == []
        assert trace["architecture_data_entity_codes"] == []

    @pytest.mark.asyncio
    async def test_task002_artifacts_keep_empty_refs(self):
        inp = _snapshot_input()
        raw = await MockProvider().generate_structured(
            "sys",
            _context_prompt(inp),
            GenerationSpecification.model_json_schema(),
        )
        for artifact in raw["artifacts"]:
            trace = artifact["traceability"]
            if trace.get("task_codes") == ["TASK-002"]:
                assert trace["requirement_codes"] == []
                assert trace["architecture_component_codes"] == []
                assert trace["architecture_api_codes"] == []
                assert trace["architecture_data_entity_codes"] == []


# ---------------------------------------------------------------------------
# C. Multiple-task union
# ---------------------------------------------------------------------------

class TestMultipleTaskUnion:
    @pytest.mark.asyncio
    async def test_union_of_two_tasks_is_deterministic(self):
        inp = _snapshot_input()
        mappings = MockProvider._extract_supplied_plan_mappings(_context_prompt(inp))
        assert mappings is not None

        node = {
            "code": "combined",
            "traceability": {"task_codes": ["TASK-001", "TASK-003"]},
        }
        MockProvider._apply_plan_mapping_traceability(
            {"modules": [node]}, mappings
        )
        trace = node["traceability"]

        # Union of two tasks' mappings only, deduplicated and sorted.
        assert trace["requirement_codes"] == sorted(
            {"CON-001", "FR-001", "NFR-001"}
        )
        assert trace["architecture_component_codes"] == sorted(
            {"CMP-003", "CMP-005", "CMP-006"}
        )
        assert trace["architecture_api_codes"] == sorted(
            {"API-001", "API-002", "API-003", "API-004"}
        )
        assert trace["architecture_data_entity_codes"] == sorted(
            {"ENT-001", "ENT-002", "ENT-003", "ENT-004", "ENT-005"}
        )
        assert trace["task_codes"] == ["TASK-001", "TASK-003"]

        # Deterministic: identical input -> identical derived references.
        node_b = {
            "code": "combined",
            "traceability": {"task_codes": ["TASK-001", "TASK-003"]},
        }
        MockProvider._apply_plan_mapping_traceability(
            {"modules": [node_b]}, mappings
        )
        assert node_b["traceability"] == trace

    @pytest.mark.asyncio
    async def test_union_with_unmapped_task_keeps_other_task_codes(self):
        inp = _snapshot_input()
        mappings = MockProvider._extract_supplied_plan_mappings(_context_prompt(inp))
        node = {
            "code": "mixed",
            "traceability": {"task_codes": ["TASK-001", "TASK-002"]},
        }
        MockProvider._apply_plan_mapping_traceability({"modules": [node]}, mappings)
        trace = node["traceability"]

        # TASK-002 (unmapped) contributes nothing; TASK-001 contributions remain.
        assert trace["requirement_codes"] == ["CON-001"]
        assert trace["architecture_component_codes"] == [
            "CMP-003", "CMP-005",
        ]
        assert trace["task_codes"] == ["TASK-001", "TASK-002"]


# ---------------------------------------------------------------------------
# D. No fabricated contextual references
# ---------------------------------------------------------------------------

class TestNoFabricatedContextReferences:
    @pytest.mark.asyncio
    async def test_unmapped_task_does_not_inherit_context_codes(self):
        inp = _snapshot_input(mappings_scope="only_002")
        raw = await MockProvider().generate_structured(
            "sys",
            _context_prompt(inp),
            GenerationSpecification.model_json_schema(),
        )
        trace = _modules_by_code(raw)["api"]

        # TASK-001 has no mapping, so the module gets no references even though
        # FR-001 / CMP-001 / API-001 / ENT-001 all exist in the supplied context.
        assert trace["task_codes"] == ["TASK-001"]
        assert trace["requirement_codes"] == []
        assert trace["architecture_component_codes"] == []
        assert trace["architecture_api_codes"] == []
        assert trace["architecture_data_entity_codes"] == []

    @pytest.mark.asyncio
    async def test_mapped_task_still_gets_only_its_own_codes(self):
        inp = _snapshot_input(mappings_scope="only_002")
        raw = await MockProvider().generate_structured(
            "sys",
            _context_prompt(inp),
            GenerationSpecification.model_json_schema(),
        )
        trace = _modules_by_code(raw)["data"]

        assert trace["task_codes"] == ["TASK-002"]
        assert trace["requirement_codes"] == ["FR-002"]
        assert trace["architecture_component_codes"] == ["CMP-001"]
        assert trace["architecture_api_codes"] == ["API-002"]
        assert trace["architecture_data_entity_codes"] == ["ENT-002"]


# ---------------------------------------------------------------------------
# E. Legacy fallback
# ---------------------------------------------------------------------------

class TestLegacyFallback:
    @pytest.mark.asyncio
    async def test_bare_prompt_keeps_legacy_canned_traceability(self):
        raw = await MockProvider().generate_structured(
            "s", "p", GenerationSpecification.model_json_schema()
        )
        trace = _modules_by_code(raw)

        assert trace["api"] == {
            "requirement_codes": ["FR-001"],
            "architecture_component_codes": ["CMP-001"],
            "task_codes": ["TASK-001"],
        }
        assert trace["data"] == {
            "requirement_codes": ["FR-001"],
            "architecture_data_entity_codes": ["ENT-001"],
            "task_codes": ["TASK-002"],
        }

    def test_no_mappings_when_plan_block_absent(self):
        assert MockProvider._extract_supplied_plan_mappings("p") is None

    def test_no_mappings_when_tables_empty(self):
        inp = _snapshot_input()
        inp.project_plan.requirement_mappings = []
        inp.project_plan.architecture_mappings = []
        assert (
            MockProvider._extract_supplied_plan_mappings(_context_prompt(inp))
            is None
        )


# ---------------------------------------------------------------------------
# F. Provenance regression (Phase 2 fix preserved)
# ---------------------------------------------------------------------------

class TestProvenanceRegression:
    @pytest.mark.asyncio
    async def test_plan_provenance_still_derived_from_supplied_plan(self):
        inp = _snapshot_input()
        raw = await MockProvider().generate_structured(
            "sys",
            _context_prompt(inp),
            GenerationSpecification.model_json_schema(),
        )
        provenance = raw["project_plan_provenance"]
        assert provenance["project_plan_id"] == "plan-v2-test"
        assert provenance["project_plan_version"] == "1"


# ---------------------------------------------------------------------------
# G. Validator compatibility
# ---------------------------------------------------------------------------

class TestValidatorCompatibility:
    @pytest.mark.asyncio
    async def test_adapted_spec_passes_agent_and_generation_validator(self):
        inp = _snapshot_input()
        agent = GenerationSpecificationAgent(provider=MockProvider())
        spec = await agent.execute(inp)

        # Agent output-safety validation (existence contract, not weakened).
        assert await agent.validate_output(spec, {"input": inp}) is True

        # Existing generation validator accepts the adapted specification.
        result = GenerationSpecificationValidator().validate(
            spec, _validation_context_for(inp)
        )
        assert result.valid is True
        assert result.errors == ()

    @pytest.mark.asyncio
    async def test_validator_rejects_foreign_plan_id_still(self):
        inp = _snapshot_input()
        raw = await MockProvider().generate_structured(
            "sys",
            _context_prompt(inp),
            GenerationSpecification.model_json_schema(),
        )
        raw["project_plan_provenance"]["project_plan_id"] = "foreign-plan-id"
        spec = GenerationSpecification.model_validate(raw)

        result = GenerationSpecificationValidator().validate(
            spec, _validation_context_for(inp)
        )
        assert result.valid is False
        assert any(
            "does not belong to the current project" in e for e in result.errors
        )