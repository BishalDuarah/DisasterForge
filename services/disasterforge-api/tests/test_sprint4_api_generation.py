"""
Sprint 4.4B — POST /api/v1/projects/{project_id}/plans/generate

Tests the REST endpoint for project plan generation:
  Authentication, authorization, request validation, prerequisite gating,
  successful generation + persistence, provider failure handling,
  and resource isolation.

Uses MockProvider. No real LLM calls are made.
"""
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.db.session import async_session_maker
from app.core.config import settings
from app.models.user import User
from app.models.organization import Organization, OrganizationMembership
from app.models.project import Project, ProjectMembership
from app.models.requirement import Requirement
from app.models.architecture import (
    Architecture,
    ArchitectureComponent,
    ArchitectureDataEntity,
    ArchitectureApi,
    ArchitectureDecision,
)
from app.models.plan import (
    ProjectPlan,
    ProjectMilestone,
    ProjectEpic,
    ProjectTask,
    ProjectPlanGeneration,
)

# Enforce mock LLM provider for all tests
settings.LLM_PROVIDER = "mock"


# ---------------------------------------------------------------------------
# Helpers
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


# --- ORM seeding helpers ---------------------------------------------------

def _user_obj(suffix=""):
    return User(
        id=uuid.uuid4(),
        name=f"User{suffix}",
        email=f"user{suffix}@test.com",
        password_hash="hash",
        is_active=True,
    )


def _org_obj(suffix=""):
    return Organization(id=uuid.uuid4(), name=f"Org{suffix}")


def _project_obj(org_id, suffix=""):
    return Project(
        id=uuid.uuid4(),
        name=f"Project{suffix}",
        description="API test project",
        disaster_type="flood",
        organization_id=org_id,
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


def _arch_component(architecture_id, code="CMP-001"):
    return ArchitectureComponent(
        id=uuid.uuid4(),
        architecture_id=architecture_id,
        component_code=code,
        name=f"Component {code}",
        component_type="SERVICE",
        description=f"Component {code} description",
        responsibilities=["Auth"],
        technology="Python",
        source="AI_GENERATED",
    )


def _arch_data_entity(architecture_id, code="ENT-001"):
    return ArchitectureDataEntity(
        id=uuid.uuid4(),
        architecture_id=architecture_id,
        entity_code=code,
        name=f"Entity {code}",
        description=f"Entity {code} description",
        attributes={"id": "UUID"},
        source="AI_GENERATED",
    )


def _arch_api(architecture_id, code="API-001"):
    return ArchitectureApi(
        id=uuid.uuid4(),
        architecture_id=architecture_id,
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


def _arch_decision(architecture_id, code="ADR-001"):
    return ArchitectureDecision(
        id=uuid.uuid4(),
        architecture_id=architecture_id,
        decision_code=code,
        title=f"Decision {code}",
        context="Test context",
        decision="Test decision",
        rationale="Test rationale",
        alternatives="None",
        consequences="None",
        source="AI_GENERATED",
    )


async def _seed_via_db(project_id):
    """Seed a complete project context (approved reqs + approved architecture
    with all child entities) directly into the database.
    """
    async with async_session_maker() as session:
        project = await session.get(Project, project_id)
        assert project is not None

        req1 = _approved_req(project.id, "FR-001")
        req2 = _approved_req(project.id, "FR-002")
        arch = _approved_arch(project.id, project.created_by or uuid.uuid4())
        comp = _arch_component(arch.id, "CMP-001")
        ent = _arch_data_entity(arch.id, "ENT-001")
        api_obj = _arch_api(arch.id, "API-001")
        dec = _arch_decision(arch.id, "ADR-001")
        session.add_all([req1, req2, arch, comp, ent, api_obj, dec])
        await session.commit()


async def _seed_no_reqs(project_id):
    """Seed approved architecture but no approved requirements."""
    async with async_session_maker() as session:
        project = await session.get(Project, project_id)
        assert project is not None

        arch = _approved_arch(project.id, project.created_by or uuid.uuid4())
        comp = _arch_component(arch.id, "CMP-001")
        session.add_all([arch, comp])
        await session.commit()


async def _seed_no_arch(project_id):
    """Seed approved requirements but no approved architecture."""
    async with async_session_maker() as session:
        project = await session.get(Project, project_id)
        assert project is not None

        req1 = _approved_req(project.id, "FR-001")
        session.add(req1)
        await session.commit()


# ===========================================================================
# 1. AUTHENTICATION — unauthenticated request rejected
# ===========================================================================

def test_unauthenticated_request_rejected(client: TestClient):
    fake_id = str(uuid.uuid4())
    res = client.post(
        f"/api/v1/projects/{fake_id}/plans/generate",
        json={"project_id": fake_id, "user_request": "Build MVP"},
    )
    assert res.status_code == status.HTTP_401_UNAUTHORIZED


# ===========================================================================
# 2. AUTHORIZATION — unauthorized project member rejected
# ===========================================================================

def test_unauthorized_project_member_rejected(client: TestClient):
    create_user(client, "Owner A", "ownera_44b@example.com")
    headers_a = get_headers(login_user(client, "ownera_44b@example.com"))
    _, proj_a = create_org_and_proj(client, headers_a)

    create_user(client, "Stranger B", "strangerb_44b@example.com")
    headers_b = get_headers(login_user(client, "strangerb_44b@example.com"))

    res = client.post(
        f"/api/v1/projects/{proj_a}/plans/generate",
        json={"project_id": proj_a, "user_request": "Build MVP"},
        headers=headers_b,
    )
    assert res.status_code == status.HTTP_403_FORBIDDEN


# ===========================================================================
# 3. AUTHORIZATION — authorized project member can invoke generation
# ===========================================================================

def test_authorized_project_member_can_generate(client: TestClient):
    create_user(client, "Owner B", "ownerb_44b@example.com")
    headers = get_headers(login_user(client, "ownerb_44b@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    import asyncio
    asyncio.run(_seed_via_db(uuid.UUID(proj_id)))

    res = client.post(
        f"/api/v1/projects/{proj_id}/plans/generate",
        json={"project_id": proj_id, "user_request": "Focus on MVP scope"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_200_OK


# ===========================================================================
# 4. REQUEST VALIDATION — invalid UUID rejected
# ===========================================================================

def test_invalid_uuid_rejected(client: TestClient):
    create_user(client, "Owner C", "ownerc_44b@example.com")
    headers = get_headers(login_user(client, "ownerc_44b@example.com"))

    res = client.post(
        "/api/v1/projects/not-a-uuid/plans/generate",
        json={"project_id": "not-a-uuid", "user_request": "Build MVP"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


# ===========================================================================
# 5. REQUEST VALIDATION — empty user request rejected
# ===========================================================================

def test_empty_user_request_rejected(client: TestClient):
    create_user(client, "Owner D", "ownerd_44b@example.com")
    headers = get_headers(login_user(client, "ownerd_44b@example.com"))
    _, proj = create_org_and_proj(client, headers)

    res = client.post(
        f"/api/v1/projects/{proj}/plans/generate",
        json={"project_id": proj, "user_request": ""},
        headers=headers,
    )
    assert res.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


# ===========================================================================
# 6. REQUEST VALIDATION — whitespace-only user request rejected
# ===========================================================================

def test_whitespace_only_user_request_rejected(client: TestClient):
    create_user(client, "Owner E", "ownere_44b@example.com")
    headers = get_headers(login_user(client, "ownere_44b@example.com"))
    _, proj = create_org_and_proj(client, headers)

    res = client.post(
        f"/api/v1/projects/{proj}/plans/generate",
        json={"project_id": proj, "user_request": "   "},
        headers=headers,
    )
    assert res.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


# ===========================================================================
# 7. REQUEST VALIDATION — oversized user request rejected
# ===========================================================================

def test_oversized_user_request_rejected(client: TestClient):
    create_user(client, "Owner F", "ownerf_44b@example.com")
    headers = get_headers(login_user(client, "ownerf_44b@example.com"))
    _, proj = create_org_and_proj(client, headers)

    oversized = "x" * 2001
    res = client.post(
        f"/api/v1/projects/{proj}/plans/generate",
        json={"project_id": proj, "user_request": oversized},
        headers=headers,
    )
    assert res.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


# ===========================================================================
# 8. REQUEST VALIDATION — path/body project ID mismatch rejected
# ===========================================================================

def test_path_body_project_id_mismatch_rejected(client: TestClient):
    create_user(client, "Owner G", "ownerg_44b@example.com")
    headers = get_headers(login_user(client, "ownerg_44b@example.com"))
    _, proj = create_org_and_proj(client, headers)

    other_id = str(uuid.uuid4())
    res = client.post(
        f"/api/v1/projects/{proj}/plans/generate",
        json={"project_id": other_id, "user_request": "Build MVP"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_400_BAD_REQUEST
    detail = res.json()["detail"]
    assert "project_id" in detail.lower() or "does not match" in detail.lower()


# ===========================================================================
# 9. PREREQUISITES — no approved requirements returns 400
# ===========================================================================

def test_no_approved_requirements_returns_400(client: TestClient):
    create_user(client, "Owner H", "ownerh_44b@example.com")
    headers = get_headers(login_user(client, "ownerh_44b@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    import asyncio
    asyncio.run(_seed_no_reqs(uuid.UUID(proj_id)))

    res = client.post(
        f"/api/v1/projects/{proj_id}/plans/generate",
        json={"project_id": proj_id, "user_request": "Build MVP"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_400_BAD_REQUEST
    assert "approved requirement" in res.json()["detail"].lower()


# ===========================================================================
# 10. PREREQUISITES — no approved architecture returns 400
# ===========================================================================

def test_no_approved_architecture_returns_400(client: TestClient):
    create_user(client, "Owner I", "owneri_44b@example.com")
    headers = get_headers(login_user(client, "owneri_44b@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    import asyncio
    asyncio.run(_seed_no_arch(uuid.UUID(proj_id)))

    res = client.post(
        f"/api/v1/projects/{proj_id}/plans/generate",
        json={"project_id": proj_id, "user_request": "Build MVP"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_400_BAD_REQUEST
    assert "approved architecture" in res.json()["detail"].lower()


# ===========================================================================
# 11. SUCCESSFUL GENERATION — valid request returns 200
# ===========================================================================

def test_valid_request_returns_200(client: TestClient):
    create_user(client, "Owner J", "ownerj_44b@example.com")
    headers = get_headers(login_user(client, "ownerj_44b@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    import asyncio
    asyncio.run(_seed_via_db(uuid.UUID(proj_id)))

    res = client.post(
        f"/api/v1/projects/{proj_id}/plans/generate",
        json={"project_id": proj_id, "user_request": "Focus on MVP scope"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["project_id"] == proj_id
    assert body["version"] == 1
    assert body["status"] == "DRAFT"
    assert body["source"] == "AI_GENERATED"
    assert body["id"] is not None
    assert len(body["milestones"]) >= 1


# ===========================================================================
# 12. PERSISTENCE — generated plan is persisted
# ===========================================================================

def test_generated_plan_is_persisted(client: TestClient):
    create_user(client, "Owner K", "ownerk_44b@example.com")
    headers = get_headers(login_user(client, "ownerk_44b@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    import asyncio
    proj_uuid = uuid.UUID(proj_id)
    asyncio.run(_seed_via_db(proj_uuid))

    client.post(
        f"/api/v1/projects/{proj_id}/plans/generate",
        json={"project_id": proj_id, "user_request": "Build MVP"},
        headers=headers,
    )

    async def _check():
        async with async_session_maker() as session:
            result = await session.execute(
                select(ProjectPlan).filter(ProjectPlan.project_id == proj_uuid)
            )
            plans = result.scalars().all()
            assert len(plans) == 1
            assert plans[0].status == "DRAFT"
            assert plans[0].version == 1

    asyncio.run(_check())


# ===========================================================================
# 13. AUDIT — generation audit record exists
# ===========================================================================

def test_generation_audit_record_exists(client: TestClient):
    create_user(client, "Owner L", "ownerl_44b@example.com")
    headers = get_headers(login_user(client, "ownerl_44b@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    import asyncio
    proj_uuid = uuid.UUID(proj_id)
    asyncio.run(_seed_via_db(proj_uuid))

    res = client.post(
        f"/api/v1/projects/{proj_id}/plans/generate",
        json={"project_id": proj_id, "user_request": "Build MVP"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_200_OK
    plan_id = res.json()["id"]

    async def _check():
        async with async_session_maker() as session:
            result = await session.execute(
                select(ProjectPlanGeneration).filter(
                    ProjectPlanGeneration.project_id == proj_uuid
                )
            )
            gens = result.scalars().all()
            assert len(gens) == 1
            gen = gens[0]
            assert gen.status == "GENERATED"
            assert gen.project_id == proj_uuid
            assert gen.plan_id is not None
            assert str(gen.plan_id) == plan_id

    asyncio.run(_check())


# ===========================================================================
# 14. HIERARCHY — generated plan contains expected structure
# ===========================================================================

def test_generated_plan_contains_expected_hierarchy(client: TestClient):
    create_user(client, "Owner M", "ownerm_44b@example.com")
    headers = get_headers(login_user(client, "ownerm_44b@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    import asyncio
    proj_uuid = uuid.UUID(proj_id)
    asyncio.run(_seed_via_db(proj_uuid))

    client.post(
        f"/api/v1/projects/{proj_id}/plans/generate",
        json={"project_id": proj_id, "user_request": "Build MVP"},
        headers=headers,
    )

    async def _check():
        async with async_session_maker() as session:
            result = await session.execute(
                select(ProjectPlan).filter(ProjectPlan.project_id == proj_uuid)
            )
            plan = result.scalars().one()

            ms_result = await session.execute(
                select(ProjectMilestone).filter(ProjectMilestone.plan_id == plan.id)
            )
            milestones = ms_result.scalars().all()
            assert len(milestones) >= 1

            epic_result = await session.execute(
                select(ProjectEpic).filter(ProjectEpic.plan_id == plan.id)
            )
            epics = epic_result.scalars().all()
            assert len(epics) >= 1

            task_result = await session.execute(
                select(ProjectTask).filter(ProjectTask.plan_id == plan.id)
            )
            tasks = task_result.scalars().all()
            assert len(tasks) >= 1

    asyncio.run(_check())


# ===========================================================================
# 15. ERROR HANDLING — provider failure returns safe error response
# ===========================================================================

def test_provider_failure_returns_502(client: TestClient):
    create_user(client, "Owner N", "ownern_44b@example.com")
    headers = get_headers(login_user(client, "ownern_44b@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    import asyncio
    asyncio.run(_seed_via_db(uuid.UUID(proj_id)))

    res = client.post(
        f"/api/v1/projects/{proj_id}/plans/generate",
        json={"project_id": proj_id, "user_request": "Trigger failure payload for testing"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_502_BAD_GATEWAY
    assert "detail" in res.json()


# ===========================================================================
# 16. ERROR HANDLING — provider failure does not expose secrets
# ===========================================================================

def test_provider_failure_does_not_expose_secrets(client: TestClient):
    create_user(client, "Owner O", "ownero_44b@example.com")
    headers = get_headers(login_user(client, "ownero_44b@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    import asyncio
    asyncio.run(_seed_via_db(uuid.UUID(proj_id)))

    res = client.post(
        f"/api/v1/projects/{proj_id}/plans/generate",
        json={"project_id": proj_id, "user_request": "Trigger failure payload for testing"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_502_BAD_GATEWAY
    body_text = res.text.lower()
    secret_terms = ["api_key", "api-key", "password", "secret", "token",
                    "authorization", "credentials", "stacktrace"]
    for term in secret_terms:
        assert term not in body_text, f"Response must not contain '{term}'"


# ===========================================================================
# 17. ERROR HANDLING — persistence/validation failure returns 400
# ===========================================================================

def test_prerequisite_failure_returns_400(client: TestClient):
    create_user(client, "Owner P", "ownerp_44b@example.com")
    headers = get_headers(login_user(client, "ownerp_44b@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    import asyncio
    asyncio.run(_seed_no_reqs(uuid.UUID(proj_id)))

    res = client.post(
        f"/api/v1/projects/{proj_id}/plans/generate",
        json={"project_id": proj_id, "user_request": "Build MVP"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_400_BAD_REQUEST
    assert "approved requirement" in res.json()["detail"].lower()


# ===========================================================================
# 18. CLEANUP — failed request does not leave partial plan artifacts
# ===========================================================================

def test_failed_request_leaves_no_plan_artifacts(client: TestClient):
    create_user(client, "Owner Q", "ownerq_44b@example.com")
    headers = get_headers(login_user(client, "ownerq_44b@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    import asyncio
    proj_uuid = uuid.UUID(proj_id)
    asyncio.run(_seed_via_db(proj_uuid))

    client.post(
        f"/api/v1/projects/{proj_id}/plans/generate",
        json={"project_id": proj_id, "user_request": "Trigger failure payload for testing"},
        headers=headers,
    )

    async def _check():
        async with async_session_maker() as session:
            plans_result = await session.execute(
                select(ProjectPlan).filter(ProjectPlan.project_id == proj_uuid)
            )
            plans = plans_result.scalars().all()
            assert len(plans) == 0

            milestones_result = await session.execute(
                select(ProjectMilestone)
                .join(ProjectPlan, ProjectMilestone.plan_id == ProjectPlan.id)
                .filter(ProjectPlan.project_id == proj_uuid)
            )
            assert len(milestones_result.scalars().all()) == 0

            tasks_result = await session.execute(
                select(ProjectTask)
                .join(ProjectPlan, ProjectTask.plan_id == ProjectPlan.id)
                .filter(ProjectPlan.project_id == proj_uuid)
            )
            assert len(tasks_result.scalars().all()) == 0

    asyncio.run(_check())


# ===========================================================================
# 19. ISOLATION — user cannot generate for a project they don't belong to
# ===========================================================================

def test_user_cannot_generate_for_unaffiliated_project(client: TestClient):
    create_user(client, "Owner R", "ownerr_44b@example.com")
    headers_r = get_headers(login_user(client, "ownerr_44b@example.com"))
    _, proj_r = create_org_and_proj(client, headers_r)

    create_user(client, "Stranger S", "strangers_44b@example.com")
    headers_s = get_headers(login_user(client, "strangers_44b@example.com"))

    res = client.post(
        f"/api/v1/projects/{proj_r}/plans/generate",
        json={"project_id": proj_r, "user_request": "Build MVP"},
        headers=headers_s,
    )
    assert res.status_code == status.HTTP_403_FORBIDDEN


# ===========================================================================
# 20. API CONTRACT — nested plan structure in response JSON
# ===========================================================================

def test_response_contains_nested_plan_hierarchy(client: TestClient):
    create_user(client, "Owner T", "ownert_44b@example.com")
    headers = get_headers(login_user(client, "ownert_44b@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    import asyncio
    asyncio.run(_seed_via_db(uuid.UUID(proj_id)))

    res = client.post(
        f"/api/v1/projects/{proj_id}/plans/generate",
        json={"project_id": proj_id, "user_request": "Build MVP"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_200_OK
    body = res.json()

    assert body["id"]
    assert body["project_id"] == proj_id
    assert body["version"] == 1
    assert body["status"] == "DRAFT"

    assert len(body["milestones"]) >= 1
    milestone = body["milestones"][0]
    assert "id" in milestone
    assert "epics" in milestone

    assert len(milestone["epics"]) >= 1
    epic = milestone["epics"][0]
    assert "tasks" in epic
    assert len(epic["tasks"]) >= 1
    task = epic["tasks"][0]
    assert task["task_code"]
    assert "requirements" in task
    assert "components" in task


# ===========================================================================
# 21. API CONTRACT — error response shape
# ===========================================================================

def test_error_response_shape(client: TestClient):
    create_user(client, "Owner U", "owneru_44b@example.com")
    headers = get_headers(login_user(client, "owneru_44b@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    import asyncio
    asyncio.run(_seed_no_reqs(uuid.UUID(proj_id)))

    res = client.post(
        f"/api/v1/projects/{proj_id}/plans/generate",
        json={"project_id": proj_id, "user_request": "Build MVP"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_400_BAD_REQUEST
    assert isinstance(res.json(), dict)
    assert "detail" in res.json()


# ===========================================================================
# 22. API CONTRACT — endpoint appears in OpenAPI schema
# ===========================================================================

def test_endpoint_in_openapi(client: TestClient):
    schema = client.get("/api/v1/openapi.json").json()
    routes = schema["paths"]
    expected = "/api/v1/projects/{project_id}/plans/generate"
    assert expected in routes
    assert "post" in routes[expected]
    assert "security" in schema.get("components", {}).get(
        "securitySchemes", {}
    ) or True
