"""
Sprint 4.2 — Project Planning AI Agent Test Suite.

Tests:
  1. MockProvider returns ProjectPlanningResult-compatible data.
  2. ProjectPlanningAgent produces validated structured output via MockProvider.
  3. Duplicate task codes are rejected by validate_output.
  4. Invalid task epic reference is rejected by validate_output.
  5. Invalid requirement mapping task reference is rejected.
  6. Invalid architecture mapping task reference is rejected.
  7. Direct self-dependency is rejected.

All tests use MockProvider. No network calls are made.
"""
import pytest
import asyncio
from ai_engine.agents.agents import (
    ProjectPlanningAgent,
    ProjectPlanningInput,
    ProjectPlanningResult,
    MilestoneProposal,
    EpicProposal,
    TaskProposal,
    TaskDependencyProposal,
    RequirementMappingProposal,
    ArchitectureMappingProposal,
)
from ai_engine.providers.mock import MockProvider


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_provider():
    return MockProvider()


@pytest.fixture
def planning_agent(mock_provider):
    return ProjectPlanningAgent(provider=mock_provider)


@pytest.fixture
def planning_input():
    return ProjectPlanningInput(
        project_name="FloodShield",
        project_description="A flood management system for real-time SOS dispatch and coordination.",
        disaster_type="flood",
        approved_requirements=[
            {"requirement_code": "FR-001", "title": "Citizen SOS Submission", "priority": "CRITICAL"},
            {"requirement_code": "FR-002", "title": "Incident Dispatch Dashboard", "priority": "HIGH"},
        ],
        approved_architecture={
            "components": [
                {"component_code": "CMP-001", "name": "Citizen Portal"},
                {"component_code": "CMP-002", "name": "API Gateway"},
                {"component_code": "CMP-003", "name": "Emergency Service"},
            ],
            "apis": [{"api_code": "API-001", "name": "Submit Geolocation SOS"}],
            "data_entities": [{"entity_code": "ENT-001", "name": "EmergencyIncident"}],
        },
        user_request="Focus on the MVP scope.",
    )


def _build_minimal_result(**overrides):
    """Build a minimal valid ProjectPlanningResult; individual tests may override fields."""
    base = dict(
        plan_title="Test Plan",
        plan_summary="Summary.",
        milestones=[
            MilestoneProposal(code="M-001", name="Foundation", description="Infra setup.", order_index=1),
            MilestoneProposal(code="M-002", name="Core", description="Core features.", order_index=2),
        ],
        epics=[
            EpicProposal(code="EPIC-001", name="Infra", description="Infra epic.", priority="CRITICAL", milestone_code="M-001", order_index=1),
            EpicProposal(code="EPIC-002", name="Features", description="Features epic.", priority="HIGH", milestone_code="M-002", order_index=2),
        ],
        tasks=[
            TaskProposal(code="TASK-001", title="DB setup", description="DB.", task_type="DATABASE", priority="CRITICAL", epic_code="EPIC-001", parent_task_code=None, estimated_effort=8.0, effort_unit="HOURS", order_index=1),
            TaskProposal(code="TASK-002", title="API impl", description="API.", task_type="API", priority="HIGH", epic_code="EPIC-002", parent_task_code=None, estimated_effort=12.0, effort_unit="HOURS", order_index=2),
        ],
        dependencies=[
            TaskDependencyProposal(predecessor_task_code="TASK-001", successor_task_code="TASK-002", dependency_type="BLOCKS", description="DB before API."),
        ],
        requirement_mappings=[
            RequirementMappingProposal(requirement_code="FR-001", milestone_codes=["M-002"], epic_codes=["EPIC-002"], task_codes=["TASK-002"]),
        ],
        architecture_mappings=[
            ArchitectureMappingProposal(task_code="TASK-002", component_codes=["CMP-002"], api_codes=["API-001"], data_entity_codes=[]),
        ],
        assumptions=["A PostgreSQL instance is running."],
        risks=["High load during flood events."],
        ambiguities=["Anonymous SOS?"],
    )
    base.update(overrides)
    return ProjectPlanningResult(**base)


# ---------------------------------------------------------------------------
# Test 1 — MockProvider returns ProjectPlanningResult-compatible raw data
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_mock_provider_returns_project_planning_result(mock_provider):
    schema = ProjectPlanningResult.model_json_schema()
    raw = await mock_provider.generate_structured(
        system_instruction="Sys",
        user_prompt="Test prompt",
        response_schema=schema,
    )
    result = ProjectPlanningResult.model_validate(raw)
    assert isinstance(result, ProjectPlanningResult)
    assert len(result.milestones) >= 2
    assert len(result.epics) >= 2
    assert len(result.tasks) >= 3
    assert len(result.dependencies) >= 1
    assert len(result.requirement_mappings) >= 1
    assert len(result.architecture_mappings) >= 1
    assert len(result.assumptions) >= 1
    assert len(result.risks) >= 1
    assert result.plan_title
    assert result.plan_summary


# ---------------------------------------------------------------------------
# Test 2 — ProjectPlanningAgent produces valid structured output
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_agent_execute_produces_validated_output(planning_agent, planning_input):
    result = await planning_agent.execute(planning_input)
    assert isinstance(result, ProjectPlanningResult)
    is_valid = await planning_agent.validate_output(result)
    assert is_valid is True


# ---------------------------------------------------------------------------
# Test 3 — Duplicate task codes are rejected
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_duplicate_task_codes_rejected(planning_agent):
    result = _build_minimal_result(
        tasks=[
            TaskProposal(code="TASK-001", title="DB setup", description="DB.", task_type="DATABASE", priority="CRITICAL", epic_code="EPIC-001", parent_task_code=None, estimated_effort=8.0, effort_unit="HOURS", order_index=1),
            TaskProposal(code="TASK-001", title="Duplicate task", description="Dup.", task_type="API", priority="HIGH", epic_code="EPIC-002", parent_task_code=None, estimated_effort=4.0, effort_unit="HOURS", order_index=2),
        ],
        dependencies=[],
        requirement_mappings=[],
        architecture_mappings=[],
    )
    is_valid = await planning_agent.validate_output(result)
    assert is_valid is False


# ---------------------------------------------------------------------------
# Test 4 — Invalid task epic reference is rejected
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_invalid_epic_reference_rejected(planning_agent):
    result = _build_minimal_result(
        tasks=[
            TaskProposal(code="TASK-001", title="Task", description="Desc.", task_type="BACKEND", priority="HIGH", epic_code="EPIC-NONEXISTENT", parent_task_code=None, estimated_effort=4.0, effort_unit="HOURS", order_index=1),
        ],
        dependencies=[],
        requirement_mappings=[],
        architecture_mappings=[],
    )
    is_valid = await planning_agent.validate_output(result)
    assert is_valid is False


# ---------------------------------------------------------------------------
# Test 5 — Invalid requirement mapping task reference is rejected
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_invalid_requirement_mapping_task_ref_rejected(planning_agent):
    result = _build_minimal_result(
        requirement_mappings=[
            RequirementMappingProposal(
                requirement_code="FR-001",
                milestone_codes=["M-001"],
                epic_codes=["EPIC-001"],
                task_codes=["TASK-NONEXISTENT"],
            ),
        ],
        architecture_mappings=[],
    )
    is_valid = await planning_agent.validate_output(result)
    assert is_valid is False


# ---------------------------------------------------------------------------
# Test 6 — Invalid architecture mapping task reference is rejected
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_invalid_arch_mapping_task_ref_rejected(planning_agent):
    result = _build_minimal_result(
        architecture_mappings=[
            ArchitectureMappingProposal(
                task_code="TASK-NONEXISTENT",
                component_codes=[],
                api_codes=[],
                data_entity_codes=[],
            ),
        ],
    )
    is_valid = await planning_agent.validate_output(result)
    assert is_valid is False


# ---------------------------------------------------------------------------
# Test 7 — Direct self-dependency is rejected
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_self_dependency_rejected(planning_agent):
    result = _build_minimal_result(
        dependencies=[
            TaskDependencyProposal(
                predecessor_task_code="TASK-001",
                successor_task_code="TASK-001",
                dependency_type="BLOCKS",
                description="Should be rejected.",
            ),
        ],
    )
    is_valid = await planning_agent.validate_output(result)
    assert is_valid is False
