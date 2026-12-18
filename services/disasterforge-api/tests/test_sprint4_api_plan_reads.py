"""
Sprint 4.4C — Project Plan Read, List & Version REST Endpoints.

Tests the read-only plan endpoints:
  GET /projects/{project_id}/plans
  GET /projects/{project_id}/plans/latest
  GET /projects/{project_id}/plans/{plan_id}
  GET /projects/{project_id}/plans/versions/{version}
  GET /projects/{project_id}/plans/generations/{generation_id}

Covers authentication, project-level RBAC/isolation, list/detail/version
behavior, full-hierarchy serialization, read-only guarantees, and route
contract ordering.

No external LLM calls are made; plans are seeded directly via the
ProjectPlanningService persistence boundary.
"""
import uuid
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from app.db.session import async_session_maker
from app.core.config import settings
from app.models.user import User
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.architecture import (
    Architecture,
    ArchitectureComponent,
    ArchitectureDataEntity,
    ArchitectureApi,
)
from app.models.plan import (
    ProjectPlan,
    ProjectPlanGeneration,
)
from app.repositories.plan import PlanRepository
from app.services.plan import ProjectPlanningService
from ai_engine.agents.agents import (
    ProjectPlanningResult,
    MilestoneProposal,
    EpicProposal,
    TaskProposal,
    TaskDependencyProposal,
    RequirementMappingProposal,
    ArchitectureMappingProposal,
)

# Enforce mock LLM provider
settings.LLM_PROVIDER = "mock"


# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------

def create_user(client: TestClient, name: str, email: str, password: str = "password123"):
    response = client.post(
        "/api/v1/auth/register",
        json={"name": name, "email": email, "password": password},
    )
    assert response.status_code == status.HTTP_201_CREATED
    return response.json()


def login_user(client: TestClient, email: str, password: str = "password123"):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == status.HTTP_200_OK
    return response.json()


def get_headers(token_resp):
    return {"Authorization": f"Bearer {token_resp['access_token']}"}


def create_org_and_proj(client: TestClient, owner_headers):
    org = client.post(
        "/api/v1/organizations",
        json={"name": "Org"},
        headers=owner_headers,
    ).json()
    proj = client.post(
        "/api/v1/projects",
        json={
            "name": "TestProject",
            "description": "Test disaster project",
            "disaster_type": "flood",
            "organization_id": org["id"],
        },
        headers=owner_headers,
    ).json()
    return org["id"], proj["id"]


# ---------------------------------------------------------------------------
# ORM/plan seeding helpers
# ---------------------------------------------------------------------------

def _user_obj(suffix=""):
    return User(
        id=uuid.uuid4(),
        name=f"User{suffix}",
        email=f"user{suffix}@test.com",
        password_hash="hash",
        is_active=True,
    )


def _approved_req(project_id, code="FR-001"):
    return Requirement(
        id=uuid.uuid4(),
        project_id=project_id,
        requirement_code=code,
        title=f"Requirement {code}",
        description=f"Description for {code}",
        requirement_type="FUNCTIONAL",
        priority="HIGH",
        source="AI_GENERATED",
        status="APPROVED",
    )


def _approved_arch(project_id, user_id, version=1):
    return Architecture(
        id=uuid.uuid4(),
        project_id=project_id,
        version=version,
        title="Approved Architecture",
        architecture_style="MODULAR_MONOLITH",
        description="Architecture for testing",
        status="APPROVED",
        source="AI_GENERATED",
        created_by=user_id,
    )


def _arch_component(arch_id, code="CMP-001"):
    return ArchitectureComponent(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        component_code=code,
        name=f"Component {code}",
        component_type="SERVICE",
        description=f"Component {code} description",
        responsibilities=["Auth"],
        technology="Python",
        source="AI_GENERATED",
    )


def _arch_data_entity(arch_id, code="ENT-001"):
    return ArchitectureDataEntity(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        entity_code=code,
        name=f"Entity {code}",
        description=f"Entity {code} description",
        attributes={"id": "UUID"},
        source="AI_GENERATED",
    )


def _arch_api(arch_id, code="API-001"):
    return ArchitectureApi(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        api_code=code,
        name=f"API {code}",
        method="POST",
        path="/api/v1/test",
        description=f"API {code} description",
        request_schema={"body": "object"},
        response_schema={"id": "string"},
        authentication_required=True,
        source="AI_GENERATED",
    )


def _build_planning_result(version_suffix="1"):
    """Deterministic, fully-populated ProjectPlanningResult with traceability."""
    return ProjectPlanningResult(
        plan_title=f"Implementation Plan v{version_suffix}",
        plan_summary="A structured implementation plan.",
        milestones=[
            MilestoneProposal(code="M-001", name="Foundation", description="Infrastructure.", order_index=1),
            MilestoneProposal(code="M-002", name="Core", description="Core features.", order_index=2),
        ],
        epics=[
            EpicProposal(code="EPIC-001", name="Infra", description="Infra setup.", priority="CRITICAL", milestone_code="M-001", order_index=1),
            EpicProposal(code="EPIC-002", name="SOS", description="SOS impl.", priority="HIGH", milestone_code="M-002", order_index=2),
        ],
        tasks=[
            TaskProposal(code="TASK-001", title="DB schema", description="Migrations.", task_type="DATABASE", priority="CRITICAL", epic_code="EPIC-001", estimated_effort=8.0, effort_unit="HOURS", order_index=1),
            TaskProposal(code="TASK-002", title="Auth service", description="JWT auth.", task_type="BACKEND", priority="CRITICAL", epic_code="EPIC-001", estimated_effort=12.0, effort_unit="HOURS", order_index=2),
            TaskProposal(code="TASK-003", title="SOS endpoint", description="POST endpoint.", task_type="API", priority="CRITICAL", epic_code="EPIC-002", estimated_effort=16.0, effort_unit="HOURS", order_index=3),
            TaskProposal(code="TASK-004", title="Dashboard", description="React dashboard.", task_type="FRONTEND", priority="HIGH", epic_code="EPIC-002", estimated_effort=20.0, effort_unit="HOURS", order_index=4),
            TaskProposal(code="TASK-005", title="SOS tests", description="pytest.", task_type="TESTING", priority="HIGH", epic_code="EPIC-002", parent_task_code="TASK-003", estimated_effort=8.0, effort_unit="HOURS", order_index=5),
        ],
        dependencies=[
            TaskDependencyProposal(predecessor_task_code="TASK-001", successor_task_code="TASK-003", dependency_type="BLOCKS", description="Schema before SOS API."),
        ],
        requirement_mappings=[
            RequirementMappingProposal(requirement_code="FR-001", milestone_codes=["M-002"], epic_codes=["EPIC-002"], task_codes=["TASK-003", "TASK-005"]),
            RequirementMappingProposal(requirement_code="FR-002", milestone_codes=["M-002"], epic_codes=["EPIC-002"], task_codes=["TASK-004"]),
        ],
        architecture_mappings=[
            ArchitectureMappingProposal(task_code="TASK-001", component_codes=["CMP-001"], api_codes=[], data_entity_codes=["ENT-001"]),
            ArchitectureMappingProposal(task_code="TASK-003", component_codes=["CMP-001"], api_codes=["API-001"], data_entity_codes=["ENT-001"]),
        ],
        assumptions=["A PostgreSQL instance is available."],
        risks=["High concurrent SOS submissions."],
        ambiguities=["Should anonymous SOS submission be supported?"],
    )


async def _create_generation(session, ctx, status_str="GENERATED"):
    repo = PlanRepository()
    return await repo.create_generation(
        db=session,
        project_id=ctx["project"].id,
        source_architecture_id=ctx["arch"].id,
        source_architecture_version=ctx["arch"].version,
        agent_type="Project Planner Agent",
        agent_version="project-planner-v1",
        prompt_version="1.0",
        model_provider="mock",
        model_name="mock-model",
        input_payload={"project_name": ctx["project"].name},
        approved_requirement_snapshot=[],
        approved_architecture_snapshot={"version": ctx["arch"].version},
        created_by=ctx["user"].id,
    )


async def _seed_plan(project_id, suffix, num_versions=2):
    """Seed the existing project (created via the API) with approved context
    and `num_versions` plan versions via the persistence service.
    Returns the project_id and a list of persisted plan ids (version order)."""
    async with async_session_maker() as session:
        project = await session.get(Project, project_id)
        assert project is not None

        # A dedicated seeding user for created_by FKs (must exist as a row).
        seed_user = _user_obj(suffix)
        session.add(seed_user)
        await session.flush()

        req1 = _approved_req(project_id, "FR-001")
        req2 = _approved_req(project_id, "FR-002")
        arch = _approved_arch(project_id, seed_user.id)
        comp = _arch_component(arch.id, "CMP-001")
        ent = _arch_data_entity(arch.id, "ENT-001")
        api = _arch_api(arch.id, "API-001")
        session.add_all([req1, req2, arch, comp, ent, api])
        await session.commit()

        ctx = {
            "project": project,
            "arch": arch,
            "user": seed_user,
        }

        plans = []
        svc = ProjectPlanningService()
        for i in range(1, num_versions + 1):
            gen = await _create_generation(session, ctx)
            await session.commit()
            plan = await svc.persist_project_plan(
                db=session,
                project_id=project_id,
                generation_id=gen.id,
                planning_result=_build_planning_result(str(i)),
                created_by=seed_user.id,
            )
            plans.append(plan.id)
            await session.commit()
        return str(project_id), [str(p) for p in plans]


# ===========================================================================
# 1. AUTHENTICATION
# ===========================================================================

def test_unauthenticated_list_rejected(client: TestClient):
    res = client.get(f"/api/v1/projects/{uuid.uuid4()}/plans")
    assert res.status_code == status.HTTP_401_UNAUTHORIZED


def test_unauthenticated_detail_rejected(client: TestClient):
    res = client.get(f"/api/v1/projects/{uuid.uuid4()}/plans/{uuid.uuid4()}")
    assert res.status_code == status.HTTP_401_UNAUTHORIZED


# ===========================================================================
# 2. AUTHORIZATION
# ===========================================================================

def test_project_member_can_list_plans(client: TestClient):
    import asyncio
    create_user(client, "Owner L1", "ownerl1@test.com")
    headers = get_headers(login_user(client, "ownerl1@test.com"))
    _, proj_id = create_org_and_proj(client, headers)
    asyncio.run(_seed_plan(uuid.UUID(proj_id), "list1", num_versions=2))

    res = client.get(f"/api/v1/projects/{proj_id}/plans", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert len(res.json()) == 2


def test_project_member_can_read_plan(client: TestClient):
    import asyncio
    create_user(client, "Owner L2", "ownerl2@test.com")
    headers = get_headers(login_user(client, "ownerl2@test.com"))
    _, proj_id = create_org_and_proj(client, headers)
    _, plan_ids = asyncio.run(_seed_plan(uuid.UUID(proj_id), "read1", num_versions=1))

    res = client.get(f"/api/v1/projects/{proj_id}/plans/{plan_ids[0]}", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["id"] == plan_ids[0]


def test_user_outside_project_cannot_list_plans(client: TestClient):
    import asyncio
    create_user(client, "Owner L3", "ownerl3@test.com")
    headers_a = get_headers(login_user(client, "ownerl3@test.com"))
    _, proj_a = create_org_and_proj(client, headers_a)
    asyncio.run(_seed_plan(uuid.UUID(proj_a), "list2", num_versions=1))

    create_user(client, "Stranger L3", "strangerl3@test.com")
    headers_b = get_headers(login_user(client, "strangerl3@test.com"))

    res = client.get(f"/api/v1/projects/{proj_a}/plans", headers=headers_b)
    assert res.status_code == status.HTTP_403_FORBIDDEN


def test_user_outside_project_cannot_read_plan(client: TestClient):
    import asyncio
    create_user(client, "Owner L4", "ownerl4@test.com")
    headers_a = get_headers(login_user(client, "ownerl4@test.com"))
    _, proj_a = create_org_and_proj(client, headers_a)
    _, plan_ids = asyncio.run(_seed_plan(uuid.UUID(proj_a), "read2", num_versions=1))

    create_user(client, "Stranger L4", "strangerl4@test.com")
    headers_b = get_headers(login_user(client, "strangerl4@test.com"))

    res = client.get(f"/api/v1/projects/{proj_a}/plans/{plan_ids[0]}", headers=headers_b)
    assert res.status_code == status.HTTP_403_FORBIDDEN


# ===========================================================================
# 3. LIST
# ===========================================================================

def test_empty_project_returns_empty_plan_list(client: TestClient):
    create_user(client, "Owner L5", "ownerl5@test.com")
    headers = get_headers(login_user(client, "ownerl5@test.com"))
    _, proj_id = create_org_and_proj(client, headers)

    res = client.get(f"/api/v1/projects/{proj_id}/plans", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json() == []


def test_list_returns_correct_plans(client: TestClient):
    import asyncio
    create_user(client, "Owner L6", "ownerl6@test.com")
    headers = get_headers(login_user(client, "ownerl6@test.com"))
    _, proj_id = create_org_and_proj(client, headers)
    asyncio.run(_seed_plan(uuid.UUID(proj_id), "list3", num_versions=3))

    res = client.get(f"/api/v1/projects/{proj_id}/plans", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    plans = res.json()
    assert len(plans) == 3
    versions = {p["version"] for p in plans}
    assert versions == {1, 2, 3}


def test_list_uses_lightweight_summary(client: TestClient):
    import asyncio
    create_user(client, "Owner L7", "ownerl7@test.com")
    headers = get_headers(login_user(client, "ownerl7@test.com"))
    _, proj_id = create_org_and_proj(client, headers)
    asyncio.run(_seed_plan(uuid.UUID(proj_id), "list4", num_versions=1))

    res = client.get(f"/api/v1/projects/{proj_id}/plans", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    plan = res.json()[0]
    # Summary must not include the full hierarchy
    assert "milestones" not in plan
    assert "dependencies" not in plan
    assert plan["version"] == 1


def test_multiple_versions_returned_correctly(client: TestClient):
    import asyncio
    create_user(client, "Owner L8", "ownerl8@test.com")
    headers = get_headers(login_user(client, "ownerl8@test.com"))
    _, proj_id = create_org_and_proj(client, headers)
    asyncio.run(_seed_plan(uuid.UUID(proj_id), "list5", num_versions=2))

    res = client.get(f"/api/v1/projects/{proj_id}/plans", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    plans = res.json()
    assert len(plans) == 2
    # ordered newest first
    assert plans[0]["version"] == 2
    assert plans[1]["version"] == 1


# ===========================================================================
# 4. LATEST
# ===========================================================================

def test_latest_returns_highest_version(client: TestClient):
    import asyncio
    create_user(client, "Owner L9", "ownerl9@test.com")
    headers = get_headers(login_user(client, "ownerl9@test.com"))
    _, proj_id = create_org_and_proj(client, headers)
    asyncio.run(_seed_plan(uuid.UUID(proj_id), "latest1", num_versions=3))

    res = client.get(f"/api/v1/projects/{proj_id}/plans/latest", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["version"] == 3


def test_latest_returns_404_when_no_plans(client: TestClient):
    create_user(client, "Owner L10", "ownerl10@test.com")
    headers = get_headers(login_user(client, "ownerl10@test.com"))
    _, proj_id = create_org_and_proj(client, headers)

    res = client.get(f"/api/v1/projects/{proj_id}/plans/latest", headers=headers)
    assert res.status_code == status.HTTP_404_NOT_FOUND


# ===========================================================================
# 5. DETAIL
# ===========================================================================

def test_get_plan_by_id_returns_complete_hierarchy(client: TestClient):
    import asyncio
    create_user(client, "Owner D1", "ownerd1@test.com")
    headers = get_headers(login_user(client, "ownerd1@test.com"))
    _, proj_id = create_org_and_proj(client, headers)
    _, plan_ids = asyncio.run(_seed_plan(uuid.UUID(proj_id), "detail1", num_versions=1))

    res = client.get(f"/api/v1/projects/{proj_id}/plans/{plan_ids[0]}", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["id"] == plan_ids[0]
    assert len(body["milestones"]) == 2
    # milestone -> epics nested
    epics = [e for m in body["milestones"] for e in m["epics"]]
    assert len(epics) == 2
    tasks = [t for e in epics for t in e["tasks"]]
    assert len(tasks) == 5


def test_nonexistent_plan_returns_404(client: TestClient):
    create_user(client, "Owner D2", "ownerd2@test.com")
    headers = get_headers(login_user(client, "ownerd2@test.com"))
    _, proj_id = create_org_and_proj(client, headers)

    res = client.get(
        f"/api/v1/projects/{proj_id}/plans/{uuid.uuid4()}",
        headers=headers,
    )
    assert res.status_code == status.HTTP_404_NOT_FOUND


def test_plan_from_another_project_returns_404(client: TestClient):
    import asyncio
    create_user(client, "Owner D3", "ownerd3@test.com")
    headers = get_headers(login_user(client, "ownerd3@test.com"))
    _, proj_a = create_org_and_proj(client, headers)
    _, proj_b = create_org_and_proj(client, headers)
    _, plan_ids = asyncio.run(_seed_plan(uuid.UUID(proj_a), "detail2", num_versions=1))

    # plan belongs to proj_a; request via proj_b path -> 404, not leak
    res = client.get(
        f"/api/v1/projects/{proj_b}/plans/{plan_ids[0]}",
        headers=headers,
    )
    assert res.status_code == status.HTTP_404_NOT_FOUND


# ===========================================================================
# 6. VERSION
# ===========================================================================

def test_get_plan_version_returns_correct_version(client: TestClient):
    import asyncio
    create_user(client, "Owner V1", "ownerv1@test.com")
    headers = get_headers(login_user(client, "ownerv1@test.com"))
    _, proj_id = create_org_and_proj(client, headers)
    asyncio.run(_seed_plan(uuid.UUID(proj_id), "ver1", num_versions=2))

    res = client.get(f"/api/v1/projects/{proj_id}/plans/versions/2", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["version"] == 2


def test_nonexistent_version_returns_404(client: TestClient):
    import asyncio
    create_user(client, "Owner V2", "ownerv2@test.com")
    headers = get_headers(login_user(client, "ownerv2@test.com"))
    _, proj_id = create_org_and_proj(client, headers)
    asyncio.run(_seed_plan(uuid.UUID(proj_id), "ver2", num_versions=1))

    res = client.get(f"/api/v1/projects/{proj_id}/plans/versions/99", headers=headers)
    assert res.status_code == status.HTTP_404_NOT_FOUND


def test_version_from_another_project_cannot_be_accessed(client: TestClient):
    import asyncio
    create_user(client, "Owner V3", "ownerv3@test.com")
    headers = get_headers(login_user(client, "ownerv3@test.com"))
    _, proj_a = create_org_and_proj(client, headers)
    _, proj_b = create_org_and_proj(client, headers)
    asyncio.run(_seed_plan(uuid.UUID(proj_a), "ver3", num_versions=2))

    res = client.get(f"/api/v1/projects/{proj_b}/plans/versions/2", headers=headers)
    assert res.status_code == status.HTTP_404_NOT_FOUND


# ===========================================================================
# 7. SERIALIZATION
# ===========================================================================

def _seed_single_full_plan(client, email, proj_id, suffix):
    import asyncio
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, plan_ids = asyncio.run(_seed_plan(uuid.UUID(proj_id), suffix, num_versions=1))
    return headers, plan_ids[0]


def test_milestones_serialize(client: TestClient):
    import asyncio
    email = "milestoneser@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    _, plan_ids = asyncio.run(_seed_plan(uuid.UUID(proj_id), "ser_m", num_versions=1))

    body = client.get(
        f"/api/v1/projects/{proj_id}/plans/{plan_ids[0]}", headers=headers
    ).json()
    milestones = body["milestones"]
    assert len(milestones) == 2
    assert {m["milestone_code"] for m in milestones} == {"M-001", "M-002"}


def test_epics_serialize(client: TestClient):
    import asyncio
    email = "epicser@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    _, plan_ids = asyncio.run(_seed_plan(uuid.UUID(proj_id), "ser_e", num_versions=1))

    body = client.get(
        f"/api/v1/projects/{proj_id}/plans/{plan_ids[0]}", headers=headers
    ).json()
    epics = [e for m in body["milestones"] for e in m["epics"]]
    assert {e["epic_code"] for e in epics} == {"EPIC-001", "EPIC-002"}


def test_tasks_serialize(client: TestClient):
    import asyncio
    email = "taskser@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    _, plan_ids = asyncio.run(_seed_plan(uuid.UUID(proj_id), "ser_t", num_versions=1))

    body = client.get(
        f"/api/v1/projects/{proj_id}/plans/{plan_ids[0]}", headers=headers
    ).json()
    tasks = [t for e in [t for m in body["milestones"] for t in m["epics"]] for t in e["tasks"]]
    assert len(tasks) == 5
    assert {t["task_code"] for t in tasks} == {
        "TASK-001", "TASK-002", "TASK-003", "TASK-004", "TASK-005",
    }


def test_dependencies_serialize(client: TestClient):
    import asyncio
    email = "depser@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    _, plan_ids = asyncio.run(_seed_plan(uuid.UUID(proj_id), "ser_d", num_versions=1))

    body = client.get(
        f"/api/v1/projects/{proj_id}/plans/{plan_ids[0]}", headers=headers
    ).json()
    assert len(body["dependencies"]) == 1
    assert body["dependencies"][0]["dependency_type"] == "BLOCKS"


def test_requirement_traceability_serializes(client: TestClient):
    import asyncio
    email = "reqser@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    _, plan_ids = asyncio.run(_seed_plan(uuid.UUID(proj_id), "ser_r", num_versions=1))

    body = client.get(
        f"/api/v1/projects/{proj_id}/plans/{plan_ids[0]}", headers=headers
    ).json()
    tasks = [t for e in [t for m in body["milestones"] for t in m["epics"]] for t in e["tasks"]]
    t3 = next(t for t in tasks if t["task_code"] == "TASK-003")
    req_codes = {r["requirement_code"] for r in t3["requirements"]}
    assert req_codes == {"FR-001"}


def test_architecture_traceability_serializes(client: TestClient):
    import asyncio
    email = "archser@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    _, plan_ids = asyncio.run(_seed_plan(uuid.UUID(proj_id), "ser_a", num_versions=1))

    body = client.get(
        f"/api/v1/projects/{proj_id}/plans/{plan_ids[0]}", headers=headers
    ).json()
    tasks = [t for e in [t for m in body["milestones"] for t in m["epics"]] for t in e["tasks"]]
    t3 = next(t for t in tasks if t["task_code"] == "TASK-003")
    assert {c["component_code"] for c in t3["components"]} == {"CMP-001"}
    assert {a["api_code"] for a in t3["apis"]} == {"API-001"}
    assert {e["entity_code"] for e in t3["data_entities"]} == {"ENT-001"}


# ===========================================================================
# 8. READ-ONLY BEHAVIOR
# ===========================================================================

def test_get_does_not_create_or_modify_plans(client: TestClient):
    import asyncio
    email = "readonly1@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    _, plan_ids = asyncio.run(_seed_plan(uuid.UUID(proj_id), "ro1", num_versions=1))
    plan_id = uuid.UUID(plan_ids[0])

    before = _count_plans(proj_id)
    for url in (
        f"/api/v1/projects/{proj_id}/plans",
        f"/api/v1/projects/{proj_id}/plans/{plan_ids[0]}",
        f"/api/v1/projects/{proj_id}/plans/latest",
        f"/api/v1/projects/{proj_id}/plans/versions/1",
    ):
        res = client.get(url, headers=headers)
        assert res.status_code == status.HTTP_200_OK

    assert _count_plans(proj_id) == before
    async def _check():
        async with async_session_maker() as session:
            plan = await session.get(ProjectPlan, plan_id)
            return plan.status, plan.title
    status_proj, title = asyncio.run(_check())
    assert status_proj == "DRAFT"
    assert title == "Implementation Plan v1"


def test_get_does_not_create_generation_records(client: TestClient):
    import asyncio
    email = "readonly2@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    _, plan_ids = asyncio.run(_seed_plan(uuid.UUID(proj_id), "ro2", num_versions=1))

    def _count_gens(pid):
        async def _inner():
            async with async_session_maker() as session:
                return (await session.execute(
                    select(func.count()).select_from(ProjectPlanGeneration)
                    .filter(ProjectPlanGeneration.project_id == pid)
                )).scalar()
        return asyncio.run(_inner())

    before = _count_gens(uuid.UUID(proj_id))
    for url in (
        f"/api/v1/projects/{proj_id}/plans/{plan_ids[0]}",
        f"/api/v1/projects/{proj_id}/plans/latest",
        f"/api/v1/projects/{proj_id}/plans/versions/1",
    ):
        res = client.get(url, headers=headers)
        assert res.status_code == status.HTTP_200_OK

    assert _count_gens(uuid.UUID(proj_id)) == before


def _count_plans(pid):
    import asyncio
    async def _inner():
        async with async_session_maker() as session:
            return (await session.execute(
                select(func.count()).select_from(ProjectPlan)
                .filter(ProjectPlan.project_id == uuid.UUID(pid))
            )).scalar()
    return asyncio.run(_inner())


# ===========================================================================
# 9. ROUTE CONTRACT / ORDERING
# ===========================================================================

def test_slash_latest_resolves_correctly(client: TestClient):
    import asyncio
    email = "route1@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    asyncio.run(_seed_plan(uuid.UUID(proj_id), "route1", num_versions=2))

    res = client.get(f"/api/v1/projects/{proj_id}/plans/latest", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["version"] == 2


def test_slash_versions_resolves_correctly(client: TestClient):
    import asyncio
    email = "route2@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    asyncio.run(_seed_plan(uuid.UUID(proj_id), "route2", num_versions=2))

    res = client.get(f"/api/v1/projects/{proj_id}/plans/versions/1", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["version"] == 1


def test_plan_id_does_not_capture_latest(client: TestClient):
    import asyncio
    email = "route3@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    asyncio.run(_seed_plan(uuid.UUID(proj_id), "route3", num_versions=1))

    # /plans/latest must NOT be treated as a plan_id (UUID). It returns a plan.
    res = client.get(f"/api/v1/projects/{proj_id}/plans/latest", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["version"] == 1


def test_plan_id_does_not_capture_versions(client: TestClient):
    import asyncio
    email = "route4@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    asyncio.run(_seed_plan(uuid.UUID(proj_id), "route4", num_versions=2))

    res = client.get(f"/api/v1/projects/{proj_id}/plans/versions/2", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["version"] == 2


# ===========================================================================
# 10. GENERATION AUDIT READ ENDPOINT
# ===========================================================================

def test_generation_read_returns_safe_summary(client: TestClient):
    import asyncio
    email = "genser@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    asyncio.run(_seed_plan(uuid.UUID(proj_id), "gen1", num_versions=1))

    async def _get_gen_id():
        async with async_session_maker() as session:
            gen = (await session.execute(
                select(ProjectPlanGeneration).filter(
                    ProjectPlanGeneration.project_id == uuid.UUID(proj_id)
                )
            )).scalars().first()
            return gen.id
    gen_id = asyncio.run(_get_gen_id())

    res = client.get(
        f"/api/v1/projects/{proj_id}/plans/generations/{gen_id}",
        headers=headers,
    )
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["id"] == str(gen_id)
    assert body["project_id"] == proj_id
    # safe metadata only — no payloads or snapshots exposed
    assert "input_payload" not in body
    assert "approved_requirement_snapshot" not in body
    assert "approved_architecture_snapshot" not in body
    assert "output_payload" not in body


def test_generation_read_scoped_to_project(client: TestClient):
    import asyncio
    email = "genser2@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_a = create_org_and_proj(client, headers)
    _, proj_b = create_org_and_proj(client, headers)
    asyncio.run(_seed_plan(uuid.UUID(proj_a), "gen2", num_versions=1))

    async def _get_gen_id():
        async with async_session_maker() as session:
            gen = (await session.execute(
                select(ProjectPlanGeneration).filter(
                    ProjectPlanGeneration.project_id == uuid.UUID(proj_a)
                )
            )).scalars().first()
            return gen.id
    gen_id = asyncio.run(_get_gen_id())

    # The generation belongs to proj_a. Requesting it via proj_b (which the
    # user also owns) must return 404 — no cross-project existence leak.
    res = client.get(
        f"/api/v1/projects/{proj_b}/plans/generations/{gen_id}",
        headers=headers,
    )
    assert res.status_code == status.HTTP_404_NOT_FOUND
