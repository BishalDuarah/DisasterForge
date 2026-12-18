"""
Sprint 4.4D — Project Plan Review, Approval & Rejection REST Endpoints.

Tests the status-transition plan endpoints:
  POST /projects/{project_id}/plans/{plan_id}/review   (DRAFT -> IN_REVIEW)
  POST /projects/{project_id}/plans/{plan_id}/approve  (IN_REVIEW -> APPROVED)
  POST /projects/{project_id}/plans/{plan_id}/reject   (IN_REVIEW -> REJECTED)

Covers valid/invalid transitions, RBAC (project roles + isolation),
approval validation (PlanValidator reuse), atomicity, response schemas,
and OpenAPI registration. No LLM calls; plans are seeded via the
persistence service.
"""
import uuid
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import select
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
from app.models.plan import ProjectPlan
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

settings.LLM_PROVIDER = "mock"


# ---------------------------------------------------------------------------
# API / seeding helpers (mirror test_sprint4_api_plan_reads.py)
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


def create_org_and_proj(client: TestClient, owner_headers, name="TestProject"):
    org = client.post(
        "/api/v1/organizations",
        json={"name": name + " Org"},
        headers=owner_headers,
    ).json()
    proj = client.post(
        "/api/v1/projects",
        json={
            "name": name,
            "description": "Test disaster project",
            "disaster_type": "flood",
            "organization_id": org["id"],
        },
        headers=owner_headers,
    ).json()
    return org["id"], proj["id"]


def get_my_user_id(client: TestClient, headers):
    return client.get("/api/v1/auth/me", headers=headers).json()["id"]


def add_project_member(client, owner_headers, project_id, user_id, role):
    res = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_id": user_id, "role": role},
        headers=owner_headers,
    )
    assert res.status_code == status.HTTP_201_CREATED, res.text
    return res.json()


def add_org_member(client, owner_headers, org_id, user_id, role="MEMBER"):
    res = client.post(
        f"/api/v1/organizations/{org_id}/members",
        json={"user_id": user_id, "role": role},
        headers=owner_headers,
    )
    assert res.status_code == status.HTTP_201_CREATED, res.text
    return res.json()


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


def _build_planning_result():
    return ProjectPlanningResult(
        plan_title="Status Plan v1",
        plan_summary="A structured implementation plan.",
        milestones=[
            MilestoneProposal(code="M-001", name="Foundation", description="Infra.", order_index=1),
        ],
        epics=[
            EpicProposal(code="EPIC-001", name="Infra", description="Infra setup.", priority="CRITICAL", milestone_code="M-001", order_index=1),
        ],
        tasks=[
            TaskProposal(code="TASK-001", title="DB schema", description="Migrations.", task_type="DATABASE", priority="CRITICAL", epic_code="EPIC-001", estimated_effort=8.0, effort_unit="HOURS", order_index=1),
            TaskProposal(code="TASK-002", title="Auth service", description="JWT auth.", task_type="BACKEND", priority="CRITICAL", epic_code="EPIC-001", estimated_effort=12.0, effort_unit="HOURS", order_index=2),
        ],
        dependencies=[
            TaskDependencyProposal(predecessor_task_code="TASK-001", successor_task_code="TASK-002", dependency_type="BLOCKS", description="Schema first."),
        ],
        requirement_mappings=[
            RequirementMappingProposal(requirement_code="FR-001", milestone_codes=["M-001"], epic_codes=["EPIC-001"], task_codes=["TASK-001", "TASK-002"]),
        ],
        architecture_mappings=[
            ArchitectureMappingProposal(task_code="TASK-001", component_codes=["CMP-001"], api_codes=[], data_entity_codes=["ENT-001"]),
            ArchitectureMappingProposal(task_code="TASK-002", component_codes=["CMP-001"], api_codes=["API-001"], data_entity_codes=["ENT-001"]),
        ],
        assumptions=["Postgres available."],
        risks=["None."],
        ambiguities=["None."],
    )


async def _create_generation(session, project, arch):
    repo = PlanRepository()
    return await repo.create_generation(
        db=session,
        project_id=project.id,
        source_architecture_id=arch.id,
        source_architecture_version=arch.version,
        agent_type="Project Planner Agent",
        agent_version="project-planner-v1",
        prompt_version="1.0",
        model_provider="mock",
        model_name="mock-model",
        input_payload={"project_name": project.name},
        approved_requirement_snapshot=[],
        approved_architecture_snapshot={"version": arch.version},
        created_by=None,
    )


async def _seed_plan(project_id, suffix):
    """Seed the API-created project with an approved context and a single
    DRAFT plan via the persistence service. Returns the plan's UUID string."""
    async with async_session_maker() as session:
        project = await session.get(Project, project_id)
        seed_user = _user_obj(suffix)
        session.add(seed_user)
        await session.flush()

        req = _approved_req(project_id, "FR-001")
        arch = _approved_arch(project_id, seed_user.id)
        comp = _arch_component(arch.id, "CMP-001")
        ent = _arch_data_entity(arch.id, "ENT-001")
        api = _arch_api(arch.id, "API-001")
        session.add_all([req, arch, comp, ent, api])
        await session.commit()

        gen = await _create_generation(session, project, arch)
        await session.commit()

        svc = ProjectPlanningService()
        plan = await svc.persist_project_plan(
            db=session,
            project_id=project_id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=seed_user.id,
        )
        await session.commit()
        return str(plan.id)


async def _set_plan_status(plan_id, status_str):
    async with async_session_maker() as session:
        plan = await session.get(ProjectPlan, uuid.UUID(plan_id))
        plan.status = status_str
        await session.commit()


async def _get_plan(plan_id):
    async with async_session_maker() as session:
        plan = await session.get(ProjectPlan, uuid.UUID(plan_id))
        return plan


async def _count_plans(project_id):
    async with async_session_maker() as session:
        return len((await session.execute(
            select(ProjectPlan).filter(ProjectPlan.project_id == project_id)
        )).scalars().all())


# ===========================================================================
# 1. AUTHENTICATION
# ===========================================================================

def test_unauthenticated_review_rejected(client: TestClient):
    res = client.post(f"/api/v1/projects/{uuid.uuid4()}/plans/{uuid.uuid4()}/review")
    assert res.status_code == status.HTTP_401_UNAUTHORIZED


def test_unauthenticated_approve_rejected(client: TestClient):
    res = client.post(f"/api/v1/projects/{uuid.uuid4()}/plans/{uuid.uuid4()}/approve")
    assert res.status_code == status.HTTP_401_UNAUTHORIZED


def test_unauthenticated_reject_rejected(client: TestClient):
    res = client.post(f"/api/v1/projects/{uuid.uuid4()}/plans/{uuid.uuid4()}/reject")
    assert res.status_code == status.HTTP_401_UNAUTHORIZED


# ===========================================================================
# 2. VALID TRANSITIONS
# ===========================================================================

def test_draft_to_in_review(client: TestClient):
    import asyncio
    email = "status_owner@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "vr1"))

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/review", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["status"] == "IN_REVIEW"

    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "IN_REVIEW"


def test_in_review_to_approved(client: TestClient):
    import asyncio
    email = "status_owner2@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "va1"))
    asyncio.run(_set_plan_status(plan_id, "IN_REVIEW"))

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["status"] == "APPROVED"
    assert body["approved_by"] == get_my_user_id(client, headers)
    assert body["approved_at"] is not None

    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "APPROVED"
    assert plan.approved_by == uuid.UUID(get_my_user_id(client, headers))


def test_in_review_to_rejected(client: TestClient):
    import asyncio
    email = "status_owner3@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "vrj1"))
    asyncio.run(_set_plan_status(plan_id, "IN_REVIEW"))

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/reject", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["status"] == "REJECTED"

    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "REJECTED"


# ===========================================================================
# 3. INVALID TRANSITIONS -> 409 CONFLICT
# ===========================================================================

def _assert_conflict(res, client, headers, proj_id, plan_id):
    assert res.status_code == status.HTTP_409_CONFLICT


def test_draft_to_approved_invalid(client: TestClient):
    import asyncio
    email = "status_inv1@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "inv1"))

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers)
    _assert_conflict(res, client, headers, proj_id, plan_id)
    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "DRAFT"


def test_draft_to_rejected_invalid(client: TestClient):
    import asyncio
    email = "status_inv2@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "inv2"))

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/reject", headers=headers)
    _assert_conflict(res, client, headers, proj_id, plan_id)
    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "DRAFT"


def test_approved_to_in_review_invalid(client: TestClient):
    import asyncio
    email = "status_inv3@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "inv3"))
    asyncio.run(_set_plan_status(plan_id, "APPROVED"))

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/review", headers=headers)
    _assert_conflict(res, client, headers, proj_id, plan_id)
    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "APPROVED"


def test_approved_to_rejected_invalid(client: TestClient):
    import asyncio
    email = "status_inv4@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "inv4"))
    asyncio.run(_set_plan_status(plan_id, "APPROVED"))

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/reject", headers=headers)
    _assert_conflict(res, client, headers, proj_id, plan_id)
    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "APPROVED"


def test_rejected_to_in_review_invalid(client: TestClient):
    import asyncio
    email = "status_inv5@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "inv5"))
    asyncio.run(_set_plan_status(plan_id, "REJECTED"))

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/review", headers=headers)
    _assert_conflict(res, client, headers, proj_id, plan_id)
    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "REJECTED"


def test_rejected_to_approved_invalid(client: TestClient):
    import asyncio
    email = "status_inv6@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "inv6"))
    asyncio.run(_set_plan_status(plan_id, "REJECTED"))

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers)
    _assert_conflict(res, client, headers, proj_id, plan_id)
    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "REJECTED"


def test_repeated_approval_invalid(client: TestClient):
    import asyncio
    email = "status_inv7@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "inv7"))

    res1 = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/review", headers=headers)
    assert res1.status_code == status.HTTP_200_OK
    res2 = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers)
    assert res2.status_code == status.HTTP_200_OK

    # Second approval on APPROVED plan -> 409
    res3 = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers)
    _assert_conflict(res3, client, headers, proj_id, plan_id)
    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "APPROVED"


def test_repeated_rejection_invalid(client: TestClient):
    import asyncio
    email = "status_inv8@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "inv8"))

    res1 = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/review", headers=headers)
    assert res1.status_code == status.HTTP_200_OK
    res2 = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/reject", headers=headers)
    assert res2.status_code == status.HTTP_200_OK

    res3 = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/reject", headers=headers)
    _assert_conflict(res3, client, headers, proj_id, plan_id)
    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "REJECTED"


def test_approve_non_review_plan_returns_409(client: TestClient):
    import asyncio
    email = "status_inv9@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "inv9"))

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers)
    _assert_conflict(res, client, headers, proj_id, plan_id)


# ===========================================================================
# 4. AUTHORIZATION / RBAC
# ===========================================================================

def test_unauthorized_project_role_cannot_approve(client: TestClient):
    import asyncio
    # Owner creates project + plan
    create_user(client, "Owner R1", "owner_r1@test.com")
    owner_headers = get_headers(login_user(client, "owner_r1@test.com"))
    org_id, proj_id = create_org_and_proj(client, owner_headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "rbac1"))
    asyncio.run(_set_plan_status(plan_id, "IN_REVIEW"))

    # Register a DEVELOPER member (same org + project)
    create_user(client, "Dev R1", "dev_r1@test.com")
    dev_headers = get_headers(login_user(client, "dev_r1@test.com"))
    dev_uid = get_my_user_id(client, dev_headers)
    add_org_member(client, owner_headers, org_id, dev_uid)
    add_project_member(client, owner_headers, proj_id, dev_uid, "DEVELOPER")

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=dev_headers)
    assert res.status_code == status.HTTP_403_FORBIDDEN

    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "IN_REVIEW"


def test_authorized_owner_can_approve(client: TestClient):
    import asyncio
    email = "owner_ok@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "ok1"))
    asyncio.run(_set_plan_status(plan_id, "IN_REVIEW"))

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["status"] == "APPROVED"


def test_manager_can_approve(client: TestClient):
    import asyncio
    create_user(client, "Owner M", "owner_m@test.com")
    owner_headers = get_headers(login_user(client, "owner_m@test.com"))
    org_id, proj_id = create_org_and_proj(client, owner_headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "mgr1"))
    asyncio.run(_set_plan_status(plan_id, "IN_REVIEW"))

    create_user(client, "Manager M", "manager_m@test.com")
    mgr_headers = get_headers(login_user(client, "manager_m@test.com"))
    mgr_uid = get_my_user_id(client, mgr_headers)
    add_org_member(client, owner_headers, org_id, mgr_uid)
    add_project_member(client, owner_headers, proj_id, mgr_uid, "MANAGER")

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=mgr_headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["status"] == "APPROVED"


def test_any_project_member_can_review(client: TestClient):
    import asyncio
    create_user(client, "Owner S1", "owner_s1@test.com")
    owner_headers = get_headers(login_user(client, "owner_s1@test.com"))
    org_id, proj_id = create_org_and_proj(client, owner_headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "s1"))

    # DEVELOPER submits for review -> allowed (require_project_member only)
    create_user(client, "Dev S1", "dev_s1@test.com")
    dev_headers = get_headers(login_user(client, "dev_s1@test.com"))
    dev_uid = get_my_user_id(client, dev_headers)
    add_org_member(client, owner_headers, org_id, dev_uid)
    add_project_member(client, owner_headers, proj_id, dev_uid, "DEVELOPER")

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/review", headers=dev_headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["status"] == "IN_REVIEW"


# ===========================================================================
# 5. PROJECT ISOLATION
# ===========================================================================

def test_plan_from_other_project_not_accessible(client: TestClient):
    import asyncio
    create_user(client, "Owner I1", "owner_i1@test.com")
    headers = get_headers(login_user(client, "owner_i1@test.com"))
    _, proj_a = create_org_and_proj(client, headers, name="ProjA")
    _, proj_b = create_org_and_proj(client, headers, name="ProjB")
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_a), "iso1"))

    # Request review via proj_b path -> plan not found (no leak)
    res = client.post(f"/api/v1/projects/{proj_b}/plans/{plan_id}/review", headers=headers)
    assert res.status_code == status.HTTP_404_NOT_FOUND

    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "DRAFT"


def test_no_cross_project_status_mutation(client: TestClient):
    import asyncio
    create_user(client, "Owner I2", "owner_i2@test.com")
    headers = get_headers(login_user(client, "owner_i2@test.com"))
    _, proj_a = create_org_and_proj(client, headers, name="GA")
    _, proj_b = create_org_and_proj(client, headers, name="GB")
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_a), "iso2"))

    # The same user owns both projects, but the plan belongs to A.
    # Operating through B must not mutate the plan in A.
    for action in ("review", "approve", "reject"):
        res = client.post(
            f"/api/v1/projects/{proj_b}/plans/{plan_id}/{action}", headers=headers
        )
        assert res.status_code == status.HTTP_404_NOT_FOUND

    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "DRAFT"


# ===========================================================================
# 6. APPROVAL VALIDATION (PlanValidator reuse)
# ===========================================================================

def test_invalid_plan_cannot_be_approved(client: TestClient):
    import asyncio
    email = "status_inval@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "val1"))
    asyncio.run(_set_plan_status(plan_id, "IN_REVIEW"))

    # Corrupt the plan's source architecture to DRAFT so validation fails.
    async def _corrupt():
        async with async_session_maker() as session:
            plan = await session.get(ProjectPlan, uuid.UUID(plan_id))
            arch = await session.get(Architecture, plan.source_architecture_id)
            arch.status = "DRAFT"
            await session.commit()
    asyncio.run(_corrupt())

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers)
    assert res.status_code == status.HTTP_409_CONFLICT

    # Validation failure leaves plan in IN_REVIEW (no partial mutation)
    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "IN_REVIEW"
    assert plan.approved_by is None
    assert plan.approved_at is None


def test_approval_failure_does_not_create_plans(client: TestClient):
    import asyncio
    email = "status_atom@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "atom1"))
    asyncio.run(_set_plan_status(plan_id, "IN_REVIEW"))

    async def _corrupt():
        async with async_session_maker() as session:
            plan = await session.get(ProjectPlan, uuid.UUID(plan_id))
            arch = await session.get(Architecture, plan.source_architecture_id)
            arch.status = "DRAFT"
            await session.commit()
    asyncio.run(_corrupt())

    before = asyncio.run(_count_plans(uuid.UUID(proj_id)))
    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers)
    assert res.status_code == status.HTTP_409_CONFLICT
    after = asyncio.run(_count_plans(uuid.UUID(proj_id)))
    assert after == before


# ===========================================================================
# 7. ATOMICITY / NO PARTIAL MUTATION
# ===========================================================================

def test_invalid_transition_does_not_mutate_plan(client: TestClient):
    import asyncio
    email = "status_vatom@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "vatom1"))
    asyncio.run(_set_plan_status(plan_id, "IN_REVIEW"))

    before_title = asyncio.run(_get_plan(plan_id)).title
    # Attempt to reject an already-APPROVED-then-rejected scenario? No —
    # attempt to approve while DRAFT is invalid. Here the plan is IN_REVIEW
    # so approving is valid; attempt a genuinely invalid transition instead:
    # set it to DRAFT via review twice is not possible. Use a direct invalid
    # target by trying to reject an APPROVED plan.
    asyncio.run(_set_plan_status(plan_id, "APPROVED"))
    res = client.post(
        f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers
    )
    assert res.status_code == status.HTTP_409_CONFLICT

    plan = asyncio.run(_get_plan(plan_id))
    assert plan.status == "APPROVED"
    assert plan.title == before_title
    assert plan.approved_at is None


# ===========================================================================
# 8. API BEHAVIOR / RESPONSE SCHEMA
# ===========================================================================

def test_review_returns_status_transition_schema(client: TestClient):
    import asyncio
    email = "status_schema@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "schema1"))

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/review", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["id"] == plan_id
    assert body["project_id"] == proj_id
    assert body["status"] == "IN_REVIEW"
    assert body["approved_by"] is None
    assert body["approved_at"] is None


def test_review_response_does_not_expose_sensitive_fields(client: TestClient):
    import asyncio
    email = "status_safe@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "safe1"))

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/review", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    for sensitive in (
        "password", "api_key", "secret", "credentials",
        "input_payload", "output_payload", "snapshot", "traceback",
    ):
        assert sensitive not in (str(body)).lower()


# ===========================================================================
# 9. OPENAPI REGISTRATION
# ===========================================================================

def test_plan_status_endpoints_registered_in_openapi(client: TestClient):
    schema = client.get("/api/v1/openapi.json").json()
    paths = schema["paths"]
    assert any(p.endswith("/review") for p in paths)
    assert any(p.endswith("/approve") for p in paths)
    assert any(p.endswith("/reject") for p in paths)

    review_path = next(p for p in paths if p.endswith("/review"))
    approve_path = next(p for p in paths if p.endswith("/approve"))
    reject_path = next(p for p in paths if p.endswith("/reject"))

    assert "post" in paths[review_path]
    assert "post" in paths[approve_path]
    assert "post" in paths[reject_path]
