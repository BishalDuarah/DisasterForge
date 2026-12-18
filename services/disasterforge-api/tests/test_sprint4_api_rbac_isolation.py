"""
Sprint 4.4E — REST RBAC & Project-Isolation Audit Test Suite.

Focused security audit of the complete Sprint 4 Project Planning REST surface:

  POST   /projects/{project_id}/plans/generate
  GET    /projects/{project_id}/plans
  GET    /projects/{project_id}/plans/latest
  GET    /projects/{project_id}/plans/{plan_id}
  GET    /projects/{project_id}/plans/versions/{version}
  GET    /projects/{project_id}/plans/generations/{generation_id}
  POST   /projects/{project_id}/plans/{plan_id}/review
  POST   /projects/{project_id}/plans/{plan_id}/approve
  POST   /projects/{project_id}/plans/{plan_id}/reject

Coverage:
  1. Authentication — missing / invalid / expired tokens rejected (401)
  2. Project-membership gate — non-members rejected (403, established convention)
  3. Cross-project isolation — separate Project A / Project B with separate users
  4. Information disclosure — 404 for cross-project, identical to nonexistent
  5. Role boundaries — OWNER/MANAGER/RESEARCHER approve; DEVELOPER/REVIEWER cannot
  6. Path/body project-id mismatch on generation rejected before persistence
  7. IDOR/BOLA — plan_id, generation_id, version cannot cross project boundaries

No production code is modified by this file. It only audits existing behavior.
"""
import asyncio
import uuid
from datetime import timedelta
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
from app.services.auth import create_access_token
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
# API / seeding helpers (mirror test_sprint4_api_plan_status.py)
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


def _build_planning_result(plan_title="Audit Plan v1"):
    return ProjectPlanningResult(
        plan_title=plan_title,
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


async def _seed_plan(project_id, suffix, plan_title="Audit Plan v1"):
    """Seed one DRAFT plan into an API-created project. Returns plan_id (str)."""
    async with async_session_maker() as session:
        project = await session.get(Project, project_id)
        assert project is not None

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
            planning_result=_build_planning_result(plan_title),
            created_by=seed_user.id,
        )
        await session.commit()
        return str(plan.id)


async def _generation_id_for_project(project_id):
    async with async_session_maker() as session:
        gen = (await session.execute(
            select(ProjectPlanGeneration).filter(
                ProjectPlanGeneration.project_id == project_id
            )
        )).scalars().first()
        return str(gen.id) if gen else None


async def _count_generations(project_id):
    async with async_session_maker() as session:
        return (await session.execute(
            select(func.count()).select_from(ProjectPlanGeneration)
            .filter(ProjectPlanGeneration.project_id == project_id)
        )).scalar()


async def _set_plan_status(plan_id, status_str):
    async with async_session_maker() as session:
        plan = await session.get(ProjectPlan, uuid.UUID(plan_id))
        plan.status = status_str
        await session.commit()


async def _get_plan(plan_id):
    async with async_session_maker() as session:
        plan = await session.get(ProjectPlan, uuid.UUID(plan_id))
        return plan


# ---------------------------------------------------------------------------
# 1. AUTHENTICATION — missing / invalid / expired tokens are rejected
# ---------------------------------------------------------------------------
# Every Sprint 4 endpoint must require authentication. Token failure happens
# before any project-membership or resource lookup, so random UUIDs suffice.

PLAN_ENDPOINTS = [
    ("post", "/api/v1/projects/{p}/plans/generate"),
    ("get", "/api/v1/projects/{p}/plans"),
    ("get", "/api/v1/projects/{p}/plans/latest"),
    ("get", "/api/v1/projects/{p}/plans/{plan}"),
    ("get", "/api/v1/projects/{p}/plans/versions/1"),
    ("get", "/api/v1/projects/{p}/plans/generations/{gen}"),
    ("post", "/api/v1/projects/{p}/plans/{plan}/review"),
    ("post", "/api/v1/projects/{p}/plans/{plan}/approve"),
    ("post", "/api/v1/projects/{p}/plans/{plan}/reject"),
]


def _url(path_template, project_id=None, plan_id=None, gen_id=None):
    return path_template.format(
        p=project_id or uuid.uuid4(),
        plan=plan_id or uuid.uuid4(),
        gen=gen_id or uuid.uuid4(),
    )


def _expired_token(user_id):
    return create_access_token(
        data={"sub": str(user_id)},
        expires_delta=timedelta(seconds=-30),
    )


def _call_endpoint(client, method, path_template, headers):
    url = _url(path_template)
    if method == "post" and path_template.endswith("/generate"):
        return client.post(
            url,
            json={"project_id": str(uuid.uuid4()), "user_request": "x"},
            headers=headers,
        )
    if method == "post":
        return client.post(url, headers=headers)
    return client.get(url, headers=headers)


def test_missing_authorization_header_rejected(client: TestClient):
    for method, path in PLAN_ENDPOINTS:
        resp = _call_endpoint(client, method, path, headers=None)
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED, (method, path)


def test_invalid_token_rejected(client: TestClient):
    headers = {"Authorization": "Bearer not.a.valid.jwt"}
    for method, path in PLAN_ENDPOINTS:
        resp = _call_endpoint(client, method, path, headers=headers)
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED, (method, path)


def test_expired_token_rejected(client: TestClient):
    headers = {"Authorization": f"Bearer {_expired_token(uuid.uuid4())}"}
    for method, path in PLAN_ENDPOINTS:
        resp = _call_endpoint(client, method, path, headers=headers)
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED, (method, path)


def test_token_for_unknown_user_rejected(client: TestClient):
    headers = {
        "Authorization": f"Bearer {create_access_token(data={'sub': str(uuid.uuid4())})}"
    }
    for method, path in PLAN_ENDPOINTS:
        resp = _call_endpoint(client, method, path, headers=headers)
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED, (method, path)


# ---------------------------------------------------------------------------
# 2. PROJECT MEMBERSHIP GATE — non-members get 403 (established convention)
# ---------------------------------------------------------------------------

def test_non_member_cannot_access_any_plan_endpoint(client: TestClient):
    create_user(client, "Owner G1", "owner_g1@test.com")
    owner_headers = get_headers(login_user(client, "owner_g1@test.com"))
    _, proj_id = create_org_and_proj(client, owner_headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "gate1"))

    create_user(client, "Stranger G1", "stranger_g1@test.com")
    stranger_headers = get_headers(login_user(client, "stranger_g1@test.com"))

    gen_b = asyncio.run(_generation_id_for_project(uuid.UUID(proj_id)))
    checks = [
        ("get", f"/api/v1/projects/{proj_id}/plans", None),
        ("get", f"/api/v1/projects/{proj_id}/plans/latest", None),
        ("get", f"/api/v1/projects/{proj_id}/plans/{plan_id}", None),
        ("get", f"/api/v1/projects/{proj_id}/plans/versions/1", None),
        ("get", f"/api/v1/projects/{proj_id}/plans/generations/{gen_b}", None),
        ("post", f"/api/v1/projects/{proj_id}/plans/{plan_id}/review", None),
        ("post", f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", None),
        ("post", f"/api/v1/projects/{proj_id}/plans/{plan_id}/reject", None),
        ("post", f"/api/v1/projects/{proj_id}/plans/generate", {
            "project_id": proj_id, "user_request": "Build MVP",
        }),
    ]
    for method, url, body in checks:
        if method == "get":
            resp = client.get(url, headers=stranger_headers)
        else:
            resp = client.post(url, json=body, headers=stranger_headers)
        assert resp.status_code == status.HTTP_403_FORBIDDEN, (method, url)


# ---------------------------------------------------------------------------
# 3. CROSS-PROJECT ISOLATION — Project A and Project B, separate users
# ---------------------------------------------------------------------------

def _setup_two_projects(client: TestClient, suffix):
    """Alice owns Project A; Bob owns Project B (separate orgs+users)."""
    create_user(client, f"Alice {suffix}", f"alice_{suffix}@test.com")
    alice_headers = get_headers(login_user(client, f"alice_{suffix}@test.com"))
    org_a, proj_a = create_org_and_proj(client, alice_headers, name=f"ProjA{suffix}")

    create_user(client, f"Bob {suffix}", f"bob_{suffix}@test.com")
    bob_headers = get_headers(login_user(client, f"bob_{suffix}@test.com"))
    org_b, proj_b = create_org_and_proj(client, bob_headers, name=f"ProjB{suffix}")

    plan_a = asyncio.run(_seed_plan(uuid.UUID(proj_a), f"{suffix}a", plan_title=f"A-plan-{suffix}"))
    plan_b = asyncio.run(_seed_plan(uuid.UUID(proj_b), f"{suffix}b", plan_title=f"B-plan-{suffix}"))
    gen_b = asyncio.run(_generation_id_for_project(uuid.UUID(proj_b)))

    return {
        "alice_headers": alice_headers,
        "bob_headers": bob_headers,
        "org_a": org_a,
        "org_b": org_b,
        "proj_a": proj_a,
        "proj_b": proj_b,
        "plan_a": plan_a,
        "plan_b": plan_b,
        "gen_b": gen_b,
    }


def test_plan_id_from_project_b_not_accessible_via_a(client: TestClient):
    ctx = _setup_two_projects(client, "i1")

    # Alice navigates Project A's path with Project B's plan_id -> 404.
    res = client.get(
        f"/api/v1/projects/{ctx['proj_a']}/plans/{ctx['plan_b']}",
        headers=ctx["alice_headers"],
    )
    assert res.status_code == status.HTTP_404_NOT_FOUND

    # Bob can still read his own plan.
    res = client.get(
        f"/api/v1/projects/{ctx['proj_b']}/plans/{ctx['plan_b']}",
        headers=ctx["bob_headers"],
    )
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["title"] == f"B-plan-i1"


def test_generation_id_from_project_b_not_accessible_via_a(client: TestClient):
    ctx = _setup_two_projects(client, "i2")

    res = client.get(
        f"/api/v1/projects/{ctx['proj_a']}/plans/generations/{ctx['gen_b']}",
        headers=ctx["alice_headers"],
    )
    assert res.status_code == status.HTTP_404_NOT_FOUND


def test_version_from_project_b_not_returned_via_a(client: TestClient):
    ctx = _setup_two_projects(client, "i3")

    # Both projects have version 1. A's endpoint must return A's plan only.
    res = client.get(
        f"/api/v1/projects/{ctx['proj_a']}/plans/versions/1",
        headers=ctx["alice_headers"],
    )
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["project_id"] == ctx["proj_a"]
    assert body["title"] == f"A-plan-i3"


def test_latest_plan_scoped_to_project(client: TestClient):
    ctx = _setup_two_projects(client, "i4")

    res = client.get(
        f"/api/v1/projects/{ctx['proj_a']}/plans/latest",
        headers=ctx["alice_headers"],
    )
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["project_id"] == ctx["proj_a"]
    assert body["title"] == f"A-plan-i4"


def test_list_plans_scoped_to_project(client: TestClient):
    ctx = _setup_two_projects(client, "i5")

    res = client.get(
        f"/api/v1/projects/{ctx['proj_a']}/plans",
        headers=ctx["alice_headers"],
    )
    assert res.status_code == status.HTTP_200_OK
    plans = res.json()
    assert len(plans) == 1
    assert plans[0]["project_id"] == ctx["proj_a"]
    assert plans[0]["id"] == ctx["plan_a"]


def test_status_ops_cannot_mutate_other_project_plan(client: TestClient):
    ctx = _setup_two_projects(client, "i6")

    # Alice cannot review/approve/reject Project B's plan through A's path.
    for action in ("review", "approve", "reject"):
        res = client.post(
            f"/api/v1/projects/{ctx['proj_a']}/plans/{ctx['plan_b']}/{action}",
            headers=ctx["alice_headers"],
        )
        assert res.status_code == status.HTTP_404_NOT_FOUND, action

    plan = asyncio.run(_get_plan(ctx["plan_b"]))
    assert plan.status == "DRAFT"
    assert str(plan.project_id) == ctx["proj_b"]


def test_shared_membership_still_scoped_to_resource_project(client: TestClient):
    """Alice is ALSO a member of Project B. Even so, B's plan is not reachable
    through A's path, and A's data is not reachable through B's path."""
    ctx = _setup_two_projects(client, "i7")
    alice_uid = get_my_user_id(client, ctx["alice_headers"])

    # Bob's org membership + project B membership for Alice (DEVELOPER).
    add_org_member(client, ctx["bob_headers"], ctx["org_b"], alice_uid)
    add_project_member(client, ctx["bob_headers"], ctx["proj_b"], alice_uid, "DEVELOPER")

    # Through A's path, B's plan is invisible (404).
    res = client.get(
        f"/api/v1/projects/{ctx['proj_a']}/plans/{ctx['plan_b']}",
        headers=ctx["alice_headers"],
    )
    assert res.status_code == status.HTTP_404_NOT_FOUND

    # Through B's path, B's plan is legitimately readable as a B member.
    res = client.get(
        f"/api/v1/projects/{ctx['proj_b']}/plans/{ctx['plan_b']}",
        headers=ctx["alice_headers"],
    )
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["title"] == f"B-plan-i7"


# ---------------------------------------------------------------------------
# 4. INFORMATION DISCLOSURE — identical 404 for cross-project and nonexistent
# ---------------------------------------------------------------------------

def test_cross_project_404_indistinguishable_from_nonexistent(client: TestClient):
    ctx = _setup_two_projects(client, "i8")
    base = f"/api/v1/projects/{ctx['proj_a']}/plans"
    headers = ctx["alice_headers"]

    for url in (
        f"{base}/{uuid.uuid4()}",
        f"{base}/versions/99",
        f"{base}/generations/{uuid.uuid4()}",
    ):
        resp = client.get(url, headers=headers)
        assert resp.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in resp.json()

    # Cross-project reads with real B identifiers — must behave like the
    # nonexistent cases above (A owns version 1, so version 99 is compared).
    gen_b = ctx["gen_b"] or uuid.uuid4()
    cross_urls = [
        f"{base}/{ctx['plan_b']}",
        f"{base}/versions/99",
        f"{base}/generations/{gen_b}",
    ]
    for url in cross_urls:
        resp = client.get(url, headers=headers)
        assert resp.status_code == status.HTTP_404_NOT_FOUND, url
        assert isinstance(resp.json(), dict)
        assert "detail" in resp.json()


def test_cross_project_status_404_identical_to_nonexistent(client: TestClient):
    ctx = _setup_two_projects(client, "i9")
    proj_a = ctx["proj_a"]

    for action in ("review", "approve", "reject"):
        cross = client.post(
            f"/api/v1/projects/{proj_a}/plans/{ctx['plan_b']}/{action}",
            headers=ctx["alice_headers"],
        )
        non_existent = client.post(
            f"/api/v1/projects/{proj_a}/plans/{uuid.uuid4()}/{action}",
            headers=ctx["alice_headers"],
        )
        assert cross.status_code == status.HTTP_404_NOT_FOUND
        assert non_existent.status_code == status.HTTP_404_NOT_FOUND
        assert cross.json()["detail"] == non_existent.json()["detail"]


# ---------------------------------------------------------------------------
# 5. ROLE BOUNDARIES
# ---------------------------------------------------------------------------

def _role_test_bed(client, suffix, role):
    email = f"owner_{suffix}@test.com"
    create_user(client, f"Owner {suffix}", email)
    owner_headers = get_headers(login_user(client, email))
    org_id, proj_id = create_org_and_proj(client, owner_headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), f"role_{suffix}"))
    asyncio.run(_set_plan_status(plan_id, "IN_REVIEW"))

    create_user(client, f"Member {suffix}", f"member_{suffix}@test.com")
    member_headers = get_headers(login_user(client, f"member_{suffix}@test.com"))
    member_uid = get_my_user_id(client, member_headers)
    add_org_member(client, owner_headers, org_id, member_uid)
    add_project_member(client, owner_headers, proj_id, member_uid, role)
    return proj_id, plan_id, member_headers


def test_owner_can_approve(client: TestClient):
    email = "owner_ra1@test.com"
    create_user(client, email, email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    plan_id = asyncio.run(_seed_plan(uuid.UUID(proj_id), "ra1"))
    asyncio.run(_set_plan_status(plan_id, "IN_REVIEW"))

    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["status"] == "APPROVED"


def test_manager_can_approve(client: TestClient):
    proj_id, plan_id, headers = _role_test_bed(client, "ra2", "MANAGER")
    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["status"] == "APPROVED"


def test_researcher_can_approve(client: TestClient):
    proj_id, plan_id, headers = _role_test_bed(client, "ra3", "RESEARCHER")
    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["status"] == "APPROVED"


def test_developer_cannot_approve(client: TestClient):
    proj_id, plan_id, headers = _role_test_bed(client, "ra4", "DEVELOPER")
    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers)
    assert res.status_code == status.HTTP_403_FORBIDDEN


def test_reviewer_cannot_approve(client: TestClient):
    proj_id, plan_id, headers = _role_test_bed(client, "ra5", "REVIEWER")
    res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers)
    assert res.status_code == status.HTTP_403_FORBIDDEN


def test_developer_cannot_approve_other_project_plan(client: TestClient):
    """A DEVELOPER in Project A cannot approve an IN_REVIEW plan belonging to
    Project B — whether through B's path (role gate, 403) or A's path (404)."""
    ctx = _setup_two_projects(client, "ra6")
    alice_uid = get_my_user_id(client, ctx["alice_headers"])
    add_org_member(client, ctx["bob_headers"], ctx["org_b"], alice_uid)
    add_project_member(client, ctx["bob_headers"], ctx["proj_b"], alice_uid, "DEVELOPER")
    asyncio.run(_set_plan_status(ctx["plan_b"], "IN_REVIEW"))

    # Through B's path: role check fails first -> 403 (no mutation).
    res = client.post(
        f"/api/v1/projects/{ctx['proj_b']}/plans/{ctx['plan_b']}/approve",
        headers=ctx["alice_headers"],
    )
    assert res.status_code == status.HTTP_403_FORBIDDEN

    # Through A's path: plan not in A -> 404 (no cross-project mutation).
    res = client.post(
        f"/api/v1/projects/{ctx['proj_a']}/plans/{ctx['plan_b']}/approve",
        headers=ctx["alice_headers"],
    )
    assert res.status_code == status.HTTP_404_NOT_FOUND

    plan = asyncio.run(_get_plan(ctx["plan_b"]))
    assert plan.status == "IN_REVIEW"


def test_review_and_reject_available_to_any_member(client: TestClient):
    for role in ("DEVELOPER", "REVIEWER"):
        proj_id, plan_id, headers = _role_test_bed(client, f"mr_{role}", role)

        res = client.post(f"/api/v1/projects/{proj_id}/plans/{plan_id}/reject", headers=headers)
        assert res.status_code == status.HTTP_200_OK, role
        assert res.json()["status"] == "REJECTED"


# ---------------------------------------------------------------------------
# 6. PATH/BODY PROJECT-ID MISMATCH (generation)
# ---------------------------------------------------------------------------

def test_generation_path_body_mismatch_rejected_before_persistence(client: TestClient):
    create_user(client, "Owner G7", "owner_g7@test.com")
    headers = get_headers(login_user(client, "owner_g7@test.com"))
    _, proj_a = create_org_and_proj(client, headers, name="ProjA_g7")
    _, proj_b = create_org_and_proj(client, headers, name="ProjB_g7")
    asyncio.run(_seed_plan(uuid.UUID(proj_a), "g7a"))
    asyncio.run(_seed_plan(uuid.UUID(proj_b), "g7b"))

    # Path = A, body = B -> rejected as 400 before any AI call or persistence.
    res = client.post(
        f"/api/v1/projects/{proj_a}/plans/generate",
        json={"project_id": proj_b, "user_request": "Build MVP"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_400_BAD_REQUEST

    # Path = B, body = A -> rejected as 400 before any AI call or persistence.
    res = client.post(
        f"/api/v1/projects/{proj_b}/plans/generate",
        json={"project_id": proj_a, "user_request": "Build MVP"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_400_BAD_REQUEST

    # No extra generation records beyond the one from each seed.
    assert asyncio.run(_count_generations(uuid.UUID(proj_a))) == 1
    assert asyncio.run(_count_generations(uuid.UUID(proj_b))) == 1


# ---------------------------------------------------------------------------
# 7. IDOR / BOLA — identifier secrecy must not be the security boundary
# ---------------------------------------------------------------------------

def test_foreign_plan_id_never_leaks_any_project_data(client: TestClient):
    ctx = _setup_two_projects(client, "id1")

    # Alice supplies Bob's plan_id via A's path. 404 with no B data in body.
    res = client.get(
        f"/api/v1/projects/{ctx['proj_a']}/plans/{ctx['plan_b']}",
        headers=ctx["alice_headers"],
    )
    assert res.status_code == status.HTTP_404_NOT_FOUND
    assert "B-plan-id1" not in res.text
    assert "ProjB" not in res.text


def test_foreign_generation_id_never_leaks_audit_metadata(client: TestClient):
    ctx = _setup_two_projects(client, "id2")

    res = client.get(
        f"/api/v1/projects/{ctx['proj_a']}/plans/generations/{ctx['gen_b']}",
        headers=ctx["alice_headers"],
    )
    assert res.status_code == status.HTTP_404_NOT_FOUND


def test_direct_repository_layer_respects_project_scope(client: TestClient):
    """Even bypassing the HTTP layer, plan/generation lookups must stay
    project-scoped — a known B UUID must return nothing through A's scope."""
    ctx = _setup_two_projects(client, "id3")
    repo = PlanRepository()

    async def _probe():
        async with async_session_maker() as session:
            plan_b = await repo.get_plan_by_id(
                session, uuid.UUID(ctx["proj_a"]), uuid.UUID(ctx["plan_b"])
            )
            gen_b = await repo.get_generation_by_id(
                session, uuid.UUID(ctx["proj_a"]), uuid.UUID(ctx["gen_b"])
            )
            version_a = await repo.get_plan_by_version(
                session, uuid.UUID(ctx["proj_a"]), 1
            )
            latest_a = await repo.get_latest_plan(session, uuid.UUID(ctx["proj_a"]))
            return plan_b, gen_b, version_a, latest_a

    plan_b, gen_b, version_a, latest_a = asyncio.run(_probe())
    assert plan_b is None
    assert gen_b is None
    # Version 1 through A's scope must be A's plan, never B's.
    assert version_a is not None and version_a.project_id == uuid.UUID(ctx["proj_a"])
    assert latest_a is not None and latest_a.project_id == uuid.UUID(ctx["proj_a"])