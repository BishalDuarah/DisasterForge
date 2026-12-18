"""
Focused hermetic MockProvider project-planning traceability tests.

Verifies that ``MockProvider`` builds a deterministic plan whose traceability
is derived entirely from the approved requirements and approved architecture
snapshots supplied in the planning prompt:

   A. Every approved requirement is represented in planning traceability.
   B. A storage constraint is traceable to the database/schema task.
   C. A non-functional latency requirement gets explicit task traceability.
   D. Architecture traceability references only supplied codes and covers
      representative components, APIs, and data entities.
   E. No fabricated requirement or architecture codes appear.
   F. Dependencies reference only existing task codes, are deterministic, and
      contain no self-dependencies or cycles.
   G. Identical input produces equivalent planning output across repeated calls.
   H. A second project with a different code set uses its own supplied codes.
   I. Legacy behavior is preserved for bare prompts (no snapshot markers) and
      the GENERATION_MODES validation set is unchanged.

No database, filesystem, network, or environment access.
"""
import asyncio
import uuid

import pytest

from ai_engine.agents.agents import ProjectPlanningAgent, ProjectPlanningInput
from ai_engine.providers.mock import MockProvider

pytestmark = pytest.mark.hermetic


# ---------------------------------------------------------------------------
# Acceptance-equivalent fixtures (current project)
# ---------------------------------------------------------------------------

def _acceptance_requirements():
    return [
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "FR-001",
            "title": "Citizen SOS Submission",
            "description": (
                "Allows users to submit distress alerts containing coordinates, "
                "phone number, and situation details."
            ),
            "requirement_type": "FUNCTIONAL",
            "priority": "CRITICAL",
        },
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "FR-002",
            "title": "Incident Dispatch Dashboard",
            "description": (
                "Provides rescue coordinators with a real-time table of active "
                "alerts for agency dispatch."
            ),
            "requirement_type": "FUNCTIONAL",
            "priority": "HIGH",
        },
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "NFR-001",
            "title": "SOS Transmission Latency",
            "description": (
                "SOS reports must be broadcast and visualised on dispatcher "
                "screens in less than 2 seconds."
            ),
            "requirement_type": "NON_FUNCTIONAL",
            "priority": "HIGH",
        },
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "CON-001",
            "title": "PostgreSQL 15 Local Storage",
            "description": (
                "The persistent storage engine must utilize PostgreSQL 15-alpine "
                "conformant tables."
            ),
            "requirement_type": "CONSTRAINT",
            "priority": "MEDIUM",
        },
    ]


def _acceptance_architecture():
    """Architecture v3 equivalent: 7 components, 5 APIs, 5 data models, 3 ADRs,
    with real requirement mappings covering all four approved requirements."""
    components = [
        {"component_code": "CMP-001", "name": "Citizen Portal", "component_type": "FRONTEND"},
        {"component_code": "CMP-002", "name": "API Gateway", "component_type": "BACKEND"},
        {"component_code": "CMP-003", "name": "Emergency Service", "component_type": "SERVICE"},
        {"component_code": "CMP-004", "name": "Alert Notification Service", "component_type": "NOTIFICATION"},
        {"component_code": "CMP-005", "name": "Incident Status Tracker", "component_type": "SERVICE"},
        {"component_code": "CMP-006", "name": "Dispatch Coordination Service", "component_type": "SERVICE"},
        {"component_code": "CMP-007", "name": "SOS Intake Service", "component_type": "BACKEND"},
    ]
    apis = [
        {"api_code": "API-001", "name": "Submit Geolocation SOS", "method": "POST"},
        {"api_code": "API-002", "name": "List Incidents", "method": "GET"},
        {"api_code": "API-003", "name": "Publish Emergency Alert", "method": "POST"},
        {"api_code": "API-004", "name": "Get Incident Status", "method": "GET"},
        {"api_code": "API-005", "name": "Dispatch Rescue Team", "method": "POST"},
    ]
    entities = [
        {"entity_code": "ENT-001", "name": "EmergencyIncident"},
        {"entity_code": "ENT-002", "name": "AlertBroadcast"},
        {"entity_code": "ENT-003", "name": "DispatchStatus"},
        {"entity_code": "ENT-004", "name": "ProjectPermission"},
        {"entity_code": "ENT-005", "name": "EmergencySubmission"},
    ]
    decisions = [
        {"decision_code": "ADR-001", "title": "Optimize Emergency Submission Latency"},
        {"decision_code": "ADR-002", "title": "Persist on PostgreSQL 15"},
        {"decision_code": "ADR-003", "title": "Use Modular Monolith style"},
    ]
    requirement_mappings = [
        {"artifact_code": "CMP-001", "requirement_code": "FR-001"},
        {"artifact_code": "CMP-002", "requirement_code": "FR-001"},
        {"artifact_code": "CMP-003", "requirement_code": "FR-001"},
        {"artifact_code": "CMP-004", "requirement_code": "FR-002"},
        {"artifact_code": "CMP-004", "requirement_code": "NFR-001"},
        {"artifact_code": "CMP-005", "requirement_code": "FR-002"},
        {"artifact_code": "CMP-006", "requirement_code": "FR-002"},
        {"artifact_code": "CMP-007", "requirement_code": "FR-001"},
        {"artifact_code": "API-001", "requirement_code": "FR-001"},
        {"artifact_code": "API-002", "requirement_code": "FR-002"},
        {"artifact_code": "API-003", "requirement_code": "FR-002"},
        {"artifact_code": "API-003", "requirement_code": "NFR-001"},
        {"artifact_code": "API-004", "requirement_code": "FR-002"},
        {"artifact_code": "API-005", "requirement_code": "FR-002"},
        {"artifact_code": "ENT-001", "requirement_code": "FR-001"},
        {"artifact_code": "ENT-001", "requirement_code": "CON-001"},
        {"artifact_code": "ENT-002", "requirement_code": "FR-002"},
        {"artifact_code": "ENT-002", "requirement_code": "NFR-001"},
        {"artifact_code": "ENT-002", "requirement_code": "CON-001"},
        {"artifact_code": "ENT-003", "requirement_code": "FR-002"},
        {"artifact_code": "ENT-003", "requirement_code": "CON-001"},
        {"artifact_code": "ENT-004", "requirement_code": "CON-001"},
        {"artifact_code": "ENT-005", "requirement_code": "FR-001"},
        {"artifact_code": "ENT-005", "requirement_code": "CON-001"},
    ]
    return {
        "architecture_id": str(uuid.uuid4()),
        "version": 3,
        "title": "Architecture v3",
        "description": "Approved modular-monolith architecture for emergency response.",
        "architecture_style": "MODULAR_MONOLITH",
        "status": "APPROVED",
        "source": "AI_GENERATED",
        "components": components,
        "apis": apis,
        "data_entities": entities,
        "architecture_decisions": decisions,
        "requirement_mappings": requirement_mappings,
    }


def _plan(requirements, architecture, project_name="FloodShield", user_request=""):
    """Run project planning through the agent + MockProvider and return the
    validated result dict and the validation boolean."""
    provider = MockProvider()
    agent = ProjectPlanningAgent(provider)
    inp = ProjectPlanningInput(
        project_name=project_name,
        project_description="Disaster response management system.",
        disaster_type="flood",
        approved_requirements=[dict(r) for r in requirements],
        approved_architecture=architecture,
        user_request=user_request,
    )
    result = asyncio.run(agent.execute(inp))
    valid = asyncio.run(agent.validate_output(result))
    return result.model_dump(), valid


def _scalar_map(result):
    return {
        m["requirement_code"]: {
            "milestone_codes": sorted(m["milestone_codes"]),
            "epic_codes": sorted(m["epic_codes"]),
            "task_codes": sorted(m["task_codes"]),
        }
        for m in result["requirement_mappings"]
    }


def _arch_refs(result):
    refs = set()
    for mapping in result["architecture_mappings"]:
        refs.update(mapping["component_codes"])
        refs.update(mapping["api_codes"])
        refs.update(mapping["data_entity_codes"])
    return refs


# ---------------------------------------------------------------------------
# A. Complete requirement coverage
# ---------------------------------------------------------------------------

def test_planning_covers_all_approved_requirements():
    requirements = _acceptance_requirements()
    result, valid = _plan(requirements, _acceptance_architecture())

    assert valid is True
    mapped = {m["requirement_code"] for m in result["requirement_mappings"]}
    assert mapped == {"FR-001", "FR-002", "NFR-001", "CON-001"}

    mapping = _scalar_map(result)
    # Every requirement is mapped to at least one real task.
    for codes in mapping.values():
        assert codes["task_codes"]

    # The plan shape is preserved: milestones, epics, tasks, dependencies.
    assert len(result["milestones"]) == 2
    assert len(result["epics"]) == 2
    assert all(t["code"].startswith("TASK-") for t in result["tasks"])
    assert result["plan_title"].startswith("FloodShield")


# ---------------------------------------------------------------------------
# B. Constraint traceability
# ---------------------------------------------------------------------------

def test_constraint_is_traceable_to_database_task():
    requirements = _acceptance_requirements()
    result, valid = _plan(requirements, _acceptance_architecture())

    assert valid is True
    mapping = _scalar_map(result)
    assert "CON-001" in mapping

    db_tasks = [
        t["code"]
        for t in result["tasks"]
        if t["task_type"] == "DATABASE" and "database" in t["title"].lower()
    ]
    assert db_tasks
    assert set(db_tasks) <= set(mapping["CON-001"]["task_codes"])
    assert mapping["CON-001"]["milestone_codes"] == ["M-001"]


# ---------------------------------------------------------------------------
# C. Non-functional requirement traceability
# ---------------------------------------------------------------------------

def test_nfr_has_explicit_verification_traceability():
    requirements = _acceptance_requirements()
    result, valid = _plan(requirements, _acceptance_architecture())

    assert valid is True
    mapping = _scalar_map(result)
    assert "NFR-001" in mapping

    task_codes = mapping["NFR-001"]["task_codes"]
    verification = [
        t["code"]
        for t in result["tasks"]
        if t["task_type"] == "TESTING" and "latency" in t["title"].lower()
    ]
    assert verification
    assert set(verification) <= set(task_codes)

    # NFR is not treated as implicitly satisfied: it has concrete task coverage.
    by_code = {t["code"]: t for t in result["tasks"]}
    for code in task_codes:
        assert code in by_code


# ---------------------------------------------------------------------------
# D. Architecture traceability
# ---------------------------------------------------------------------------

def test_architecture_traceability_uses_supplied_codes_and_representative_kinds():
    architecture = _acceptance_architecture()
    result, valid = _plan(_acceptance_requirements(), architecture)

    assert valid is True
    supplied = (set(architecture["components"][i]["component_code"] for i in range(7))
                | set(a["api_code"] for a in architecture["apis"])
                | set(e["entity_code"] for e in architecture["data_entities"]))
    refs = _arch_refs(result)
    assert refs
    assert refs <= supplied

    # Representative artifacts of each supported kind appear somewhere in the
    # plan's architecture mappings (components, APIs, data entities).
    by_kind = {
        "component": [m["component_codes"] for m in result["architecture_mappings"]],
        "api": [m["api_codes"] for m in result["architecture_mappings"]],
        "entity": [m["data_entity_codes"] for m in result["architecture_mappings"]],
    }
    for kind in ("component", "api", "entity"):
        assert any(bool(codes) for codes in by_kind[kind])

    # The SOS/submission implementation task references the supplied SOS API.
    sos_tasks = [
        m for m in result["architecture_mappings"]
        if "API-001" in m["api_codes"]
    ]
    assert sos_tasks


def test_explicit_component_requirement_mappings_support_generic_names():
    requirements = [
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "FR-001",
            "title": "Emergency incident management",
            "description": "Manage emergency incident records and lifecycle.",
            "requirement_type": "FUNCTIONAL",
            "priority": "HIGH",
        },
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "FR-002",
            "title": "Requirement FR-002",
            "description": "Description for FR-002",
            "requirement_type": "FUNCTIONAL",
            "priority": "HIGH",
        },
    ]
    architecture = {
        "architecture_id": str(uuid.uuid4()),
        "version": 1,
        "title": "Approved Architecture",
        "description": "Architecture for integration testing",
        "architecture_style": "MODULAR_MONOLITH",
        "components": [
            {"component_code": "CMP-001", "name": "Component CMP-001"},
            {"component_code": "CMP-002", "name": "Component CMP-002"},
            {"component_code": "CMP-003", "name": "Component CMP-003"},
        ],
        "apis": [],
        "data_entities": [],
        "architecture_decisions": [],
        "requirement_mappings": [
            {"artifact_code": "CMP-001", "requirement_code": "FR-001"},
        ],
    }

    result, valid = _plan(requirements, architecture)

    assert valid is True
    mapped_components = {
        code
        for mapping in result["architecture_mappings"]
        for code in mapping["component_codes"]
    }
    assert mapped_components == {"CMP-001"}
    assert any(
        "CMP-001" in mapping["component_codes"]
        for mapping in result["architecture_mappings"]
    )


# ---------------------------------------------------------------------------
# E. No fabricated codes
# ---------------------------------------------------------------------------

def test_no_fabricated_requirement_or_architecture_codes():
    requirements = _acceptance_requirements()
    architecture = _acceptance_architecture()
    result, valid = _plan(requirements, architecture)

    assert valid is True
    supplied_reqs = {r["requirement_code"] for r in requirements}
    for mapping in result["requirement_mappings"]:
        assert mapping["requirement_code"] in supplied_reqs
        for code in mapping["task_codes"]:
            assert any(t["code"] == code for t in result["tasks"])

    supplied_arch = _arch_refs_named(architecture)
    refs = _arch_refs(result)
    assert refs <= supplied_arch


def _arch_refs_named(architecture):
    codes = set()
    for a in architecture.get("components", []):
        codes.add(a["component_code"])
    for a in architecture.get("apis", []):
        codes.add(a["api_code"])
    for a in architecture.get("data_entities", []):
        codes.add(a["entity_code"])
    return codes


# ---------------------------------------------------------------------------
# F. Dependency correctness
# ---------------------------------------------------------------------------

def test_dependencies_are_correct_deterministic_and_acyclic():
    requirements = _acceptance_requirements()
    architecture = _acceptance_architecture()

    first, v1 = _plan(requirements, architecture)
    second, v2 = _plan(requirements, architecture)
    assert v1 is True and v2 is True

    task_codes = {t["code"] for t in first["tasks"]}
    dependency_pairs = [
        (d["predecessor_task_code"], d["successor_task_code"])
        for d in first["dependencies"]
    ]
    assert dependency_pairs

    # No self-dependencies, all codes exist.
    for pred, succ in dependency_pairs:
        assert pred in task_codes and succ in task_codes
        assert pred != succ

    # Deterministic across calls.
    assert dependency_pairs == [
        (d["predecessor_task_code"], d["successor_task_code"])
        for d in second["dependencies"]
    ]

    # Acyclic (topological scan must visit every task).
    graph = {t: set() for t in task_codes}
    indegree = {t: 0 for t in task_codes}
    for pred, succ in dependency_pairs:
        graph[pred].add(succ)
        indegree[succ] += 1
    import collections
    queue = collections.deque(t for t, deg in indegree.items() if deg == 0)
    visited = 0
    while queue:
        node = queue.popleft()
        visited += 1
        for nxt in sorted(graph[node]):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    assert visited == len(task_codes)

    # Meaningful prerequisites: feature/status/alert/coordination tasks precede the
# latency verification, and the SOS API is an (indirect) prerequisite of it.
    predecessors_of = {}
    for pred, succ in dependency_pairs:
        predecessors_of.setdefault(succ, set()).add(pred)
    assert predecessors_of["TASK-007"] == {"TASK-004", "TASK-005", "TASK-006"}

    reachable = set()
    stack = list(predecessors_of["TASK-007"])
    while stack:
        node = stack.pop()
        if node in reachable:
            continue
        reachable.add(node)
        stack.extend(predecessors_of.get(node, ()))
    assert "TASK-003" in reachable


# ---------------------------------------------------------------------------
# G. Determinism
# ---------------------------------------------------------------------------

def test_planning_is_deterministic():
    requirements = _acceptance_requirements()
    architecture = _acceptance_architecture()

    first, _ = _plan(requirements, architecture)
    second, _ = _plan(requirements, architecture)
    third, _ = _plan(requirements, architecture, user_request="expand traceability")

    # Identical input -> identical output, regardless of the instruction text.
    assert first == second
    assert second == third

    # Task order and codes are stable.
    assert [t["code"] for t in first["tasks"]] == [t["code"] for t in second["tasks"]]


# ---------------------------------------------------------------------------
# H. Genericity across a second project
# ---------------------------------------------------------------------------

def test_planning_is_generic_across_second_project():
    requirements = [
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "REQ-10",
            "title": "Field Alert Broadcast",
            "description": (
                "Broadcast field alert notifications to coordinators and agencies "
                "in real time."
            ),
            "requirement_type": "FUNCTIONAL",
            "priority": "CRITICAL",
        },
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "REQ-20",
            "title": "Postgres Local Storage",
            "description": (
                "Persist alerts and dispatch records to PostgreSQL conformant tables."
            ),
            "requirement_type": "CONSTRAINT",
            "priority": "MEDIUM",
        },
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "NFR-90",
            "title": "Alert Delivery Latency",
            "description": (
                "Alerts must reach coordinator dashboards within 500 milliseconds."
            ),
            "requirement_type": "NON_FUNCTIONAL",
            "priority": "HIGH",
        },
    ]
    architecture = {
        "architecture_id": str(uuid.uuid4()),
        "version": 1,
        "architecture_style": "MICROSERVICES",
        "components": [
            {"component_code": "SVC-AL-01", "name": "Alert Service"},
            {"component_code": "SVC-DS-02", "name": "Dispatch Service"},
            {"component_code": "SVC-AUTH-03", "name": "Auth Service"},
        ],
        "apis": [
            {"api_code": "EP-ALERT", "name": "Publish Alert"},
            {"api_code": "EP-DISPTCH", "name": "Dispatch Team"},
        ],
        "data_entities": [
            {"entity_code": "MDL-ALERT", "name": "AlertRecord"},
            {"entity_code": "MDL-AUTH", "name": "ProjectPermission"},
        ],
        "architecture_decisions": [
            {"decision_code": "DEC-STORAGE", "title": "PostgreSQL Storage"},
            {"decision_code": "DEC-LATC", "title": "Low Latency Path"},
        ],
        "requirement_mappings": [
            {"artifact_code": "SVC-AL-01", "requirement_code": "REQ-10"},
            {"artifact_code": "EP-ALERT", "requirement_code": "REQ-10"},
            {"artifact_code": "MDL-ALERT", "requirement_code": "REQ-10"},
            {"artifact_code": "MDL-AUTH", "requirement_code": "REQ-20"},
            {"artifact_code": "SVC-AUTH-03", "requirement_code": "NFR-90"},
            {"artifact_code": "EP-DISPTCH", "requirement_code": "NFR-90"},
        ],
    }

    result, valid = _plan(requirements, architecture, project_name="TerraScan")
    assert valid is True

    assert result["plan_title"].startswith("TerraScan")
    mapped = {m["requirement_code"] for m in result["requirement_mappings"]}
    assert mapped == {"REQ-10", "REQ-20", "NFR-90"}

    refs = _arch_refs(result)
    assert refs
    # No acceptance-project codes leak through: references stay in the supplied set.
    assert not (refs & {"CMP-001", "API-001", "ENT-001", "FR-001", "NFR-001", "CON-001"})
    supplied = {
        "SVC-AL-01", "SVC-DS-02", "SVC-AUTH-03", "EP-ALERT", "EP-DISPTCH",
        "MDL-ALERT", "MDL-AUTH",
    }
    assert refs <= supplied

    # The constraint maps to the database-schema task in the second project too.
    mapping = _scalar_map(result)
    db_tasks = [t["code"] for t in result["tasks"] if t["task_type"] == "DATABASE"]
    assert db_tasks and set(db_tasks) <= set(mapping["REQ-20"]["task_codes"])


# ---------------------------------------------------------------------------
# I. Legacy preservation
# ---------------------------------------------------------------------------

def test_legacy_planning_preserved_for_bare_prompt():
    provider = MockProvider()
    schema = {"title": "ProjectPlanningResult"}
    raw = asyncio.run(
        provider.generate_structured("sys", "Test prompt", schema)
    )

    # Stable legacy literal: FloodShield plan with 2/2/5 shape.
    assert raw["plan_title"] == "FloodShield Implementation Plan v1"
    assert len(raw["milestones"]) == 2
    assert len(raw["epics"]) == 2
    assert len(raw["tasks"]) == 5
    assert len(raw["dependencies"]) >= 1
    assert len(raw["requirement_mappings"]) >= 1
    assert len(raw["architecture_mappings"]) >= 1


def test_generation_modes_and_planning_shape_unchanged():
    assert MockProvider.GENERATION_MODES == frozenset({
        "VALID",
        "CANONICAL",
        "INVALID_JSON",
        "INVALID_SCHEMA",
        "INVALID_ARTIFACT_REFERENCE",
        "DUPLICATE_ARTIFACT_PATH",
        "CIRCULAR_DEPENDENCY",
        "FABRICATED_REFERENCE",
        "WRONG_TEMPLATE",
        "WRONG_PROFILE",
    })
    # A bare planning prompt still returns a structurally valid plan.
    provider = MockProvider()
    raw = asyncio.run(
        provider.generate_structured("sys", "Test prompt", {"title": "ProjectPlanningResult"})
    )
    for field in (
        "plan_title", "plan_summary", "milestones", "epics", "tasks",
        "dependencies", "requirement_mappings", "architecture_mappings",
    ):
        assert field in raw


def test_planning_validates_against_agent_schema():
    requirements = _acceptance_requirements()
    result, valid = _plan(requirements, _acceptance_architecture())
    assert valid is True
    for task in result["tasks"]:
        assert task["epic_code"] in {"EPIC-001", "EPIC-002"}
        assert task["priority"] in {"CRITICAL", "HIGH", "MEDIUM", "LOW"}
        assert task["task_type"] in {
            "FEATURE", "BACKEND", "FRONTEND", "DATABASE", "API", "AI",
            "TESTING", "DOCUMENTATION", "DEVOPS", "SECURITY", "INTEGRATION",
            "RESEARCH", "OTHER",
        }