"""
Sprint 4.4A — REST API Schemas & Response Models Test Suite.

Tests:
  1.  Valid generation request
  2.  Empty generation request rejected
  3.  Whitespace-only request rejected
  4.  Generation response serialization
  5.  Failed generation response does not expose secrets
  6.  ProjectPlan response serialization
  7.  Nested milestone serialization
  8.  Nested epic serialization
  9.  Nested task serialization
  10. Dependency serialization
  11. Requirement traceability serialization
  12. Architecture traceability serialization
  13. Plan summary serialization
  14. Plan detail serialization
  15. Existing status enums serialize correctly

All tests are pure Pydantic — no database, no routes, no FastAPI.
"""
import pytest
import uuid
from datetime import datetime, timezone

from app.schemas.plan import (
    PlanGenerationRequest,
    PlanGenerationResponse,
    ProjectPlanResponse,
    ProjectPlanSummary,
    MilestoneResponse,
    EpicResponse,
    TaskResponse,
    DependencyResponse,
    RequirementRef,
    ComponentRef,
    ApiRef,
    DataEntityRef,
)


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_uuid():
    return uuid.uuid4()


@pytest.fixture
def sample_datetime():
    return datetime(2026, 1, 15, 10, 30, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# 1. Valid generation request
# ---------------------------------------------------------------------------

class TestGenerationRequestValid:
    def test_valid_request(self):
        req = PlanGenerationRequest(
            project_id=uuid.uuid4(),
            user_request="Focus on MVP scope for flood management.",
        )
        assert req.project_id is not None
        assert req.user_request == "Focus on MVP scope for flood management."

    def test_valid_request_is_trimmed(self):
        req = PlanGenerationRequest(
            project_id=uuid.uuid4(),
            user_request="  Focus on MVP  ",
        )
        assert req.user_request == "Focus on MVP"


# ---------------------------------------------------------------------------
# 2. Empty generation request rejected
# ---------------------------------------------------------------------------

class TestGenerationRequestEmpty:
    def test_empty_string_rejected(self):
        with pytest.raises(Exception):
            PlanGenerationRequest(
                project_id=uuid.uuid4(),
                user_request="",
            )

    def test_empty_string_validation_error(self):
        with pytest.raises(Exception) as exc_info:
            PlanGenerationRequest(
                project_id=uuid.uuid4(),
                user_request="",
            )
        assert "user_request" in str(exc_info.value).lower() or "string" in str(exc_info.value).lower()


# ---------------------------------------------------------------------------
# 3. Whitespace-only request rejected
# ---------------------------------------------------------------------------

class TestGenerationRequestWhitespace:
    def test_whitespace_only_rejected(self):
        with pytest.raises(Exception):
            PlanGenerationRequest(
                project_id=uuid.uuid4(),
                user_request="   ",
            )

    def test_newlines_only_rejected(self):
        with pytest.raises(Exception):
            PlanGenerationRequest(
                project_id=uuid.uuid4(),
                user_request="\n\n\n",
            )


# ---------------------------------------------------------------------------
# 4. Generation response serialization
# ---------------------------------------------------------------------------

class TestGenerationResponseSerialization:
    def test_successful_generation(self, sample_uuid, sample_datetime):
        gen = PlanGenerationResponse(
            id=sample_uuid,
            project_id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            source_architecture_id=uuid.uuid4(),
            source_architecture_version=1,
            agent_type="ProjectPlanningAgent",
            agent_version="1.0.0",
            prompt_version="1.0",
            model_provider="gemini",
            model_name="gemini-2.0-flash",
            status="GENERATED",
            latency_ms=3500,
            input_tokens=1200,
            output_tokens=800,
            total_tokens=2000,
            created_by=uuid.uuid4(),
            created_at=sample_datetime,
            completed_at=sample_datetime,
        )
        data = gen.model_dump()
        assert data["id"] == sample_uuid
        assert data["status"] == "GENERATED"
        assert data["agent_type"] == "ProjectPlanningAgent"
        assert data["latency_ms"] == 3500
        assert data["total_tokens"] == 2000
        assert data["error_code"] is None
        assert data["error_message"] is None

    def test_json_serialization(self, sample_uuid, sample_datetime):
        gen = PlanGenerationResponse(
            id=sample_uuid,
            project_id=uuid.uuid4(),
            source_architecture_id=uuid.uuid4(),
            source_architecture_version=1,
            agent_type="ProjectPlanningAgent",
            agent_version="1.0.0",
            prompt_version="1.0",
            model_provider="mock",
            model_name="mock-model",
            status="GENERATED",
            created_at=sample_datetime,
        )
        json_str = gen.model_dump_json()
        restored = PlanGenerationResponse.model_validate_json(json_str)
        assert restored.id == sample_uuid


# ---------------------------------------------------------------------------
# 5. Failed generation response does not expose secrets
# ---------------------------------------------------------------------------

class TestGenerationResponseNoSecrets:
    def test_failed_generation_has_no_secrets(self, sample_datetime):
        gen = PlanGenerationResponse(
            id=uuid.uuid4(),
            project_id=uuid.uuid4(),
            source_architecture_id=uuid.uuid4(),
            source_architecture_version=1,
            agent_type="ProjectPlanningAgent",
            agent_version="1.0.0",
            prompt_version="1.0",
            model_provider="gemini",
            model_name="gemini-2.0-flash",
            status="FAILED",
            created_at=sample_datetime,
            error_code="PREREQUISITE_MISSING",
            error_message="Project has no approved requirements.",
        )
        data = gen.model_dump()
        secret_fields = ["api_key", "password", "secret", "token", "authorization",
                         "credentials", "env", "environment"]
        for field in secret_fields:
            assert field not in data, f"Secret field '{field}' should not be exposed"

    def test_failed_generation_model_dump_no_internal_fields(self, sample_datetime):
        gen = PlanGenerationResponse(
            id=uuid.uuid4(),
            project_id=uuid.uuid4(),
            source_architecture_id=uuid.uuid4(),
            source_architecture_version=1,
            agent_type="ProjectPlanningAgent",
            agent_version="1.0.0",
            prompt_version="1.0",
            model_provider="gemini",
            model_name="gemini-2.0-flash",
            status="FAILED",
            created_at=sample_datetime,
            error_code="AGENT_ERROR",
            error_message="Unexpected failure.",
        )
        data = gen.model_dump()
        internal_fields = ["api_key", "raw_provider", "stack_trace", "env_vars",
                           "authorization_header", "provider_credential"]
        for field in internal_fields:
            assert field not in data


# ---------------------------------------------------------------------------
# 6. ProjectPlan response serialization
# ---------------------------------------------------------------------------

class TestProjectPlanResponseSerialization:
    def test_plan_response_basic_fields(self, sample_datetime):
        plan = ProjectPlanResponse(
            id=uuid.uuid4(),
            project_id=uuid.uuid4(),
            version=1,
            title="FloodShield MVP Plan",
            description="MVP implementation plan.",
            status="DRAFT",
            source="AI_GENERATED",
            source_architecture_id=uuid.uuid4(),
            source_architecture_version=1,
            created_by=uuid.uuid4(),
            created_at=sample_datetime,
            updated_at=sample_datetime,
        )
        data = plan.model_dump()
        assert data["version"] == 1
        assert data["title"] == "FloodShield MVP Plan"
        assert data["status"] == "DRAFT"
        assert data["source"] == "AI_GENERATED"
        assert data["milestones"] == []
        assert data["dependencies"] == []

    def test_plan_response_with_approval(self, sample_datetime):
        plan = ProjectPlanResponse(
            id=uuid.uuid4(),
            project_id=uuid.uuid4(),
            version=2,
            title="Plan v2",
            description="Approved plan.",
            status="APPROVED",
            source="AI_GENERATED",
            source_architecture_id=uuid.uuid4(),
            source_architecture_version=1,
            approved_by=uuid.uuid4(),
            approved_at=sample_datetime,
            created_at=sample_datetime,
            updated_at=sample_datetime,
        )
        data = plan.model_dump()
        assert data["status"] == "APPROVED"
        assert data["approved_by"] is not None
        assert data["approved_at"] is not None


# ---------------------------------------------------------------------------
# 7. Nested milestone serialization
# ---------------------------------------------------------------------------

class TestMilestoneSerialization:
    def test_milestone_response(self, sample_datetime):
        ms = MilestoneResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            milestone_code="M-001",
            name="Foundation",
            description="Infrastructure setup.",
            order_index=1,
            target_description="Set up core infrastructure.",
            source="AI_GENERATED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
        )
        data = ms.model_dump()
        assert data["milestone_code"] == "M-001"
        assert data["name"] == "Foundation"
        assert data["order_index"] == 1
        assert data["epics"] == []
        assert data["requirements"] == []

    def test_milestone_with_nested_epics(self, sample_datetime):
        epic = EpicResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            milestone_id=uuid.uuid4(),
            epic_code="EPIC-001",
            name="Infra",
            description="Infrastructure epic.",
            priority="CRITICAL",
            order_index=1,
            source="AI_GENERATED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
        )
        ms = MilestoneResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            milestone_code="M-001",
            name="Foundation",
            description="Infrastructure setup.",
            order_index=1,
            target_description="Set up core infrastructure.",
            source="AI_GENERATED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
            epics=[epic],
        )
        data = ms.model_dump()
        assert len(data["epics"]) == 1
        assert data["epics"][0]["epic_code"] == "EPIC-001"


# ---------------------------------------------------------------------------
# 8. Nested epic serialization
# ---------------------------------------------------------------------------

class TestEpicSerialization:
    def test_epic_response(self, sample_datetime):
        epic = EpicResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            milestone_id=uuid.uuid4(),
            epic_code="EPIC-001",
            name="Core Features",
            description="Core feature epic.",
            priority="HIGH",
            order_index=1,
            source="AI_GENERATED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
        )
        data = epic.model_dump()
        assert data["epic_code"] == "EPIC-001"
        assert data["priority"] == "HIGH"
        assert data["tasks"] == []

    def test_epic_with_nested_tasks(self, sample_datetime):
        task = TaskResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            epic_id=uuid.uuid4(),
            task_code="T-001",
            title="Setup DB",
            description="Configure database.",
            task_type="DATABASE",
            priority="CRITICAL",
            status="TODO",
            estimated_effort=8.0,
            effort_unit="HOURS",
            order_index=1,
            source="AI_GENERATED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
        )
        epic = EpicResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            epic_code="EPIC-001",
            name="Core",
            description="Core.",
            priority="HIGH",
            order_index=1,
            source="AI_GENERATED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
            tasks=[task],
        )
        data = epic.model_dump()
        assert len(data["tasks"]) == 1
        assert data["tasks"][0]["task_code"] == "T-001"


# ---------------------------------------------------------------------------
# 9. Nested task serialization
# ---------------------------------------------------------------------------

class TestTaskSerialization:
    def test_task_response(self, sample_datetime):
        task = TaskResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            epic_id=uuid.uuid4(),
            parent_task_id=None,
            task_code="T-001",
            title="Implement SOS Endpoint",
            description="Build the citizen SOS submission endpoint.",
            task_type="BACKEND",
            priority="CRITICAL",
            status="TODO",
            estimated_effort=16.0,
            effort_unit="HOURS",
            order_index=1,
            source="AI_GENERATED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
        )
        data = task.model_dump()
        assert data["task_type"] == "BACKEND"
        assert data["effort_unit"] == "HOURS"
        assert data["parent_task_id"] is None
        assert data["requirements"] == []
        assert data["components"] == []
        assert data["apis"] == []
        assert data["data_entities"] == []

    def test_task_with_parent(self, sample_datetime):
        parent_id = uuid.uuid4()
        task = TaskResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            epic_id=uuid.uuid4(),
            parent_task_id=parent_id,
            task_code="T-002",
            title="Subtask",
            description="A subtask.",
            task_type="API",
            priority="HIGH",
            status="IN_PROGRESS",
            estimated_effort=4.0,
            effort_unit="HOURS",
            order_index=2,
            source="AI_GENERATED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
        )
        data = task.model_dump()
        assert str(data["parent_task_id"]) == str(parent_id)
        assert data["status"] == "IN_PROGRESS"


# ---------------------------------------------------------------------------
# 10. Dependency serialization
# ---------------------------------------------------------------------------

class TestDependencySerialization:
    def test_dependency_response(self, sample_datetime):
        dep = DependencyResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            predecessor_task_id=uuid.uuid4(),
            successor_task_id=uuid.uuid4(),
            dependency_type="BLOCKS",
            description="T-001 blocks T-002",
            created_at=sample_datetime,
        )
        data = dep.model_dump()
        assert data["dependency_type"] == "BLOCKS"
        assert data["description"] == "T-001 blocks T-002"
        assert data["predecessor_task_id"] is not None
        assert data["successor_task_id"] is not None

    def test_dependency_types(self, sample_datetime):
        for dep_type in ["BLOCKS", "DEPENDS_ON", "RELATED_TO"]:
            dep = DependencyResponse(
                id=uuid.uuid4(),
                plan_id=uuid.uuid4(),
                predecessor_task_id=uuid.uuid4(),
                successor_task_id=uuid.uuid4(),
                dependency_type=dep_type,
                description="Test dep.",
                created_at=sample_datetime,
            )
            assert dep.dependency_type == dep_type


# ---------------------------------------------------------------------------
# 11. Requirement traceability serialization
# ---------------------------------------------------------------------------

class TestRequirementTraceability:
    def test_requirement_ref(self, sample_uuid):
        req = RequirementRef(id=sample_uuid, requirement_code="FR-001")
        data = req.model_dump()
        assert data["id"] == sample_uuid
        assert data["requirement_code"] == "FR-001"

    def test_task_with_requirement_refs(self, sample_datetime):
        task = TaskResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            task_code="T-001",
            title="Task",
            description="Desc.",
            task_type="BACKEND",
            priority="HIGH",
            status="TODO",
            estimated_effort=8.0,
            effort_unit="HOURS",
            order_index=1,
            source="AI_GENERATED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
            requirements=[
                RequirementRef(id=uuid.uuid4(), requirement_code="FR-001"),
                RequirementRef(id=uuid.uuid4(), requirement_code="NFR-002"),
            ],
        )
        data = task.model_dump()
        assert len(data["requirements"]) == 2
        codes = {r["requirement_code"] for r in data["requirements"]}
        assert codes == {"FR-001", "NFR-002"}


# ---------------------------------------------------------------------------
# 12. Architecture traceability serialization
# ---------------------------------------------------------------------------

class TestArchitectureTraceability:
    def test_component_ref(self):
        ref = ComponentRef(id=uuid.uuid4(), component_code="CMP-001", name="Citizen Portal")
        data = ref.model_dump()
        assert data["component_code"] == "CMP-001"
        assert data["name"] == "Citizen Portal"

    def test_api_ref(self):
        ref = ApiRef(id=uuid.uuid4(), api_code="API-001", name="Submit SOS")
        data = ref.model_dump()
        assert data["api_code"] == "API-001"

    def test_data_entity_ref(self):
        ref = DataEntityRef(id=uuid.uuid4(), entity_code="ENT-001", name="EmergencyIncident")
        data = ref.model_dump()
        assert data["entity_code"] == "ENT-001"

    def test_task_with_architecture_refs(self, sample_datetime):
        task = TaskResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            task_code="T-001",
            title="Task",
            description="Desc.",
            task_type="BACKEND",
            priority="HIGH",
            status="TODO",
            estimated_effort=8.0,
            effort_unit="HOURS",
            order_index=1,
            source="AI_GENERATED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
            components=[
                ComponentRef(id=uuid.uuid4(), component_code="CMP-001", name="Portal"),
            ],
            apis=[
                ApiRef(id=uuid.uuid4(), api_code="API-001", name="Submit SOS"),
            ],
            data_entities=[
                DataEntityRef(id=uuid.uuid4(), entity_code="ENT-001", name="Incident"),
            ],
        )
        data = task.model_dump()
        assert len(data["components"]) == 1
        assert len(data["apis"]) == 1
        assert len(data["data_entities"]) == 1


# ---------------------------------------------------------------------------
# 13. Plan summary serialization
# ---------------------------------------------------------------------------

class TestPlanSummarySerialization:
    def test_plan_summary(self, sample_datetime):
        summary = ProjectPlanSummary(
            id=uuid.uuid4(),
            project_id=uuid.uuid4(),
            version=1,
            title="MVP Plan",
            status="DRAFT",
            source="AI_GENERATED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
        )
        data = summary.model_dump()
        assert data["version"] == 1
        assert data["title"] == "MVP Plan"
        assert data["status"] == "DRAFT"
        # Summary should NOT have milestones, epics, tasks
        assert "milestones" not in data
        assert "epics" not in data
        assert "tasks" not in data

    def test_plan_summary_json_roundtrip(self, sample_datetime):
        summary = ProjectPlanSummary(
            id=uuid.uuid4(),
            project_id=uuid.uuid4(),
            version=3,
            title="Plan v3",
            status="APPROVED",
            source="AI_REFINED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
        )
        json_str = summary.model_dump_json()
        restored = ProjectPlanSummary.model_validate_json(json_str)
        assert restored.version == 3
        assert restored.status == "APPROVED"


# ---------------------------------------------------------------------------
# 14. Plan detail serialization
# ---------------------------------------------------------------------------

class TestPlanDetailSerialization:
    def test_full_plan_detail(self, sample_datetime):
        task = TaskResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            epic_id=uuid.uuid4(),
            task_code="T-001",
            title="Setup DB",
            description="Configure database.",
            task_type="DATABASE",
            priority="CRITICAL",
            status="TODO",
            estimated_effort=8.0,
            effort_unit="HOURS",
            order_index=1,
            source="AI_GENERATED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
            requirements=[RequirementRef(id=uuid.uuid4(), requirement_code="FR-001")],
            components=[ComponentRef(id=uuid.uuid4(), component_code="CMP-001", name="DB")],
        )
        epic = EpicResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            milestone_id=uuid.uuid4(),
            epic_code="EPIC-001",
            name="Foundation",
            description="Foundation epic.",
            priority="CRITICAL",
            order_index=1,
            source="AI_GENERATED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
            tasks=[task],
        )
        milestone = MilestoneResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            milestone_code="M-001",
            name="Phase 1",
            description="First phase.",
            order_index=1,
            target_description="Complete foundation.",
            source="AI_GENERATED",
            created_at=sample_datetime,
            updated_at=sample_datetime,
            epics=[epic],
        )
        dep = DependencyResponse(
            id=uuid.uuid4(),
            plan_id=uuid.uuid4(),
            predecessor_task_id=uuid.uuid4(),
            successor_task_id=uuid.uuid4(),
            dependency_type="BLOCKS",
            description="T-001 blocks T-002",
            created_at=sample_datetime,
        )
        plan = ProjectPlanResponse(
            id=uuid.uuid4(),
            project_id=uuid.uuid4(),
            version=1,
            title="Full Plan",
            description="Complete plan.",
            status="DRAFT",
            source="AI_GENERATED",
            source_architecture_id=uuid.uuid4(),
            source_architecture_version=1,
            created_at=sample_datetime,
            updated_at=sample_datetime,
            milestones=[milestone],
            dependencies=[dep],
        )
        data = plan.model_dump()
        assert len(data["milestones"]) == 1
        assert len(data["milestones"][0]["epics"]) == 1
        assert len(data["milestones"][0]["epics"][0]["tasks"]) == 1
        assert data["milestones"][0]["epics"][0]["tasks"][0]["requirements"][0]["requirement_code"] == "FR-001"
        assert data["milestones"][0]["epics"][0]["tasks"][0]["components"][0]["component_code"] == "CMP-001"
        assert len(data["dependencies"]) == 1

    def test_plan_detail_json_roundtrip(self, sample_datetime):
        plan = ProjectPlanResponse(
            id=uuid.uuid4(),
            project_id=uuid.uuid4(),
            version=1,
            title="Test",
            description="Test plan.",
            status="DRAFT",
            source="AI_GENERATED",
            source_architecture_id=uuid.uuid4(),
            source_architecture_version=1,
            created_at=sample_datetime,
            updated_at=sample_datetime,
            milestones=[
                MilestoneResponse(
                    id=uuid.uuid4(),
                    plan_id=uuid.uuid4(),
                    milestone_code="M-001",
                    name="M1",
                    description="Desc",
                    order_index=1,
                    target_description="Target",
                    source="AI_GENERATED",
                    created_at=sample_datetime,
                    updated_at=sample_datetime,
                )
            ],
        )
        json_str = plan.model_dump_json()
        restored = ProjectPlanResponse.model_validate_json(json_str)
        assert restored.version == 1
        assert len(restored.milestones) == 1
        assert restored.milestones[0].milestone_code == "M-001"


# ---------------------------------------------------------------------------
# 15. Existing status enums serialize correctly
# ---------------------------------------------------------------------------

class TestStatusEnums:
    def test_plan_statuses(self, sample_datetime):
        for status in ["DRAFT", "IN_REVIEW", "APPROVED", "REJECTED"]:
            plan = ProjectPlanResponse(
                id=uuid.uuid4(),
                project_id=uuid.uuid4(),
                version=1,
                title="Test",
                description="Test.",
                status=status,
                source="AI_GENERATED",
                source_architecture_id=uuid.uuid4(),
                source_architecture_version=1,
                created_at=sample_datetime,
                updated_at=sample_datetime,
            )
            assert plan.status == status
            assert plan.model_dump()["status"] == status

    def test_generation_statuses(self, sample_datetime):
        for status in ["RUNNING", "GENERATED", "FAILED"]:
            gen = PlanGenerationResponse(
                id=uuid.uuid4(),
                project_id=uuid.uuid4(),
                source_architecture_id=uuid.uuid4(),
                source_architecture_version=1,
                agent_type="ProjectPlanningAgent",
                agent_version="1.0.0",
                prompt_version="1.0",
                model_provider="mock",
                model_name="mock-model",
                status=status,
                created_at=sample_datetime,
            )
            assert gen.status == status

    def test_task_statuses(self, sample_datetime):
        for status in ["TODO", "IN_PROGRESS", "BLOCKED", "COMPLETED", "CANCELLED"]:
            task = TaskResponse(
                id=uuid.uuid4(),
                plan_id=uuid.uuid4(),
                task_code="T-001",
                title="Task",
                description="Desc.",
                task_type="BACKEND",
                priority="HIGH",
                status=status,
                estimated_effort=8.0,
                effort_unit="HOURS",
                order_index=1,
                source="AI_GENERATED",
                created_at=sample_datetime,
                updated_at=sample_datetime,
            )
            assert task.status == status

    def test_task_priorities(self, sample_datetime):
        for priority in ["CRITICAL", "HIGH", "MEDIUM", "LOW"]:
            task = TaskResponse(
                id=uuid.uuid4(),
                plan_id=uuid.uuid4(),
                task_code="T-001",
                title="Task",
                description="Desc.",
                task_type="BACKEND",
                priority=priority,
                status="TODO",
                estimated_effort=8.0,
                effort_unit="HOURS",
                order_index=1,
                source="AI_GENERATED",
                created_at=sample_datetime,
                updated_at=sample_datetime,
            )
            assert task.priority == priority

    def test_epic_priorities(self, sample_datetime):
        for priority in ["CRITICAL", "HIGH", "MEDIUM", "LOW"]:
            epic = EpicResponse(
                id=uuid.uuid4(),
                plan_id=uuid.uuid4(),
                epic_code="EPIC-001",
                name="Epic",
                description="Desc.",
                priority=priority,
                order_index=1,
                source="AI_GENERATED",
                created_at=sample_datetime,
                updated_at=sample_datetime,
            )
            assert epic.priority == priority

    def test_dependency_types(self, sample_datetime):
        for dep_type in ["BLOCKS", "DEPENDS_ON", "RELATED_TO"]:
            dep = DependencyResponse(
                id=uuid.uuid4(),
                plan_id=uuid.uuid4(),
                predecessor_task_id=uuid.uuid4(),
                successor_task_id=uuid.uuid4(),
                dependency_type=dep_type,
                description="Dep.",
                created_at=sample_datetime,
            )
            assert dep.dependency_type == dep_type

    def test_task_types(self, sample_datetime):
        task_types = [
            "FEATURE", "BACKEND", "FRONTEND", "DATABASE", "API",
            "AI", "TESTING", "DOCUMENTATION", "DEVOPS", "SECURITY",
            "INTEGRATION", "RESEARCH", "OTHER",
        ]
        for tt in task_types:
            task = TaskResponse(
                id=uuid.uuid4(),
                plan_id=uuid.uuid4(),
                task_code="T-001",
                title="Task",
                description="Desc.",
                task_type=tt,
                priority="HIGH",
                status="TODO",
                estimated_effort=8.0,
                effort_unit="HOURS",
                order_index=1,
                source="AI_GENERATED",
                created_at=sample_datetime,
                updated_at=sample_datetime,
            )
            assert task.task_type == tt

    def test_effort_units(self, sample_datetime):
        for unit in ["HOURS", "DAYS", "STORY_POINTS"]:
            task = TaskResponse(
                id=uuid.uuid4(),
                plan_id=uuid.uuid4(),
                task_code="T-001",
                title="Task",
                description="Desc.",
                task_type="BACKEND",
                priority="HIGH",
                status="TODO",
                estimated_effort=8.0,
                effort_unit=unit,
                order_index=1,
                source="AI_GENERATED",
                created_at=sample_datetime,
                updated_at=sample_datetime,
            )
            assert task.effort_unit == unit

    def test_source_values(self, sample_datetime):
        for source in ["AI_GENERATED", "AI_REFINED", "HUMAN_CREATED", "HUMAN_REFINED"]:
            plan = ProjectPlanResponse(
                id=uuid.uuid4(),
                project_id=uuid.uuid4(),
                version=1,
                title="Test",
                description="Test.",
                status="DRAFT",
                source=source,
                source_architecture_id=uuid.uuid4(),
                source_architecture_version=1,
                created_at=sample_datetime,
                updated_at=sample_datetime,
            )
            assert plan.source == source
