"""
Sprint 4.4F — Project Planning End-to-End Integration & API Audit Suite.

Exercises the full Sprint 4 Project Planning REST/API layer as one coherent
system: auth -> RBAC -> source gating -> AI generation -> audit -> persistence
-> hierarchy -> traceability -> versioning -> validation -> status transitions
-> immutability -> isolation -> error/transaction boundaries -> OpenAPI contract.

Everything runs over HTTP against the API. No real Gemini calls; MockProvider
is used throughout (settings.LLM_PROVIDER = "mock").
"""
import asyncio
import uuid

import httpx
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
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
    ProjectMilestone,
    ProjectEpic,
    ProjectTask,
    ProjectTaskDependency,
    ProjectPlanGeneration,
)
from app.repositories.plan import PlanRepository
from app.services.plan import ProjectPlanningService
import app.services.plan as plan_service_module
from ai_engine.providers.mock import MockProvider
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


def get_my_user_id(client: TestClient, headers):
    return client.get("/api/v1/auth/me", headers=headers).json()["id"]


def create_org_and_proj(client: TestClient, owner_headers, name="IntegrationProject"):
    org = client.post(
        "/api/v1/organizations",
        json={"name": name + " Org"},
        headers=owner_headers,
    ).json()
    proj = client.post(
        "/api/v1/projects",
        json={
            "name": name,
            "description": "Integration test disaster project",
            "disaster_type": "flood",
            "organization_id": org["id"],
        },
        headers=owner_headers,
    ).json()
    return org["id"], proj["id"]


def make_project(client: TestClient, owner_headers, org_id, name):
    proj = client.post(
        "/api/v1/projects",
        json={
            "name": name,
            "description": "Integration test disaster project",
            "disaster_type": "flood",
            "organization_id": org_id,
        },
        headers=owner_headers,
    ).json()
    return proj["id"]


# ---------------------------------------------------------------------------
# ORM seeding helpers (mirror conventions of the sibling Sprint 4 suites)
# ---------------------------------------------------------------------------

def _req(project_id, code="FR-001", req_status="APPROVED"):
    return Requirement(
        id=uuid.uuid4(),
        project_id=project_id,
        requirement_code=code,
        title=f"Requirement {code}",
        description=f"Description for {code}",
        requirement_type="FUNCTIONAL",
        priority="HIGH",
        source="AI_GENERATED",
        status=req_status,
    )


def _arch(project_id, user_id, version=1, arch_status="APPROVED"):
    return Architecture(
        id=uuid.uuid4(),
        project_id=project_id,
        version=version,
        title="Approved Architecture",
        architecture_style="MODULAR_MONOLITH",
        description="Architecture for integration testing",
        status=arch_status,
        source="AI_GENERATED",
        created_by=user_id,
    )


def _component(architecture_id, code="CMP-001", requirements=None):
    return ArchitectureComponent(
        id=uuid.uuid4(),
        architecture_id=architecture_id,
        component_code=code,
        name=f"Component {code}",
        component_type="SERVICE",
        description=f"Component {code} description",
        responsibilities=["Auth", "Routing"],
        technology="Python",
        source="AI_GENERATED",
        requirements=requirements or [],
    )


def _entity(architecture_id, code="ENT-001"):
    return ArchitectureDataEntity(
        id=uuid.uuid4(),
        architecture_id=architecture_id,
        entity_code=code,
        name=f"Entity {code}",
        description=f"Entity {code} description",
        attributes={"id": "UUID"},
        source="AI_GENERATED",
    )


def _api(architecture_id, code="API-001"):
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


async def _seed_full_context(project_id):
    """Seed two approved requirements and an approved architecture with the
    full artifact set referenced by the deterministic MockProvider plan."""
    async with async_session_maker() as session:
        project = await session.get(Project, project_id)
        assert project is not None
        user_id = project.created_by or uuid.uuid4()
        req1 = _req(project.id, "FR-001", "APPROVED")
        req1.title = "Emergency incident management"
        req1.description = "Manage emergency incident records and lifecycle."
        req2 = _req(project.id, "FR-002", "APPROVED")
        session.add_all([req1, req2])
        arch = _arch(project.id, user_id, version=1, arch_status="APPROVED")
        session.add(arch)
        await session.flush()
        session.add_all(
            [
                _component(arch.id, "CMP-001", requirements=[req1]),
                _component(arch.id, "CMP-002"),
                _component(arch.id, "CMP-003"),
                _entity(arch.id, "ENT-001"),
                _api(arch.id, "API-001"),
            ]
        )
        await session.commit()


async def _seed_gating_context(project_id, scenario):
    """Seed the minimum prerequisite context for a gating scenario."""
    async with async_session_maker() as session:
        project = await session.get(Project, project_id)
        assert project is not None
        user_id = project.created_by or uuid.uuid4()
        objs = []
        if scenario in ("no_requirement", "only_draft_requirement", "only_rejected_requirement"):
            if scenario == "only_draft_requirement":
                objs.append(_req(project.id, "FR-001", "DRAFT"))
            elif scenario == "only_rejected_requirement":
                objs.append(_req(project.id, "FR-001", "REJECTED"))
        else:
            objs.append(_req(project.id, "FR-001", "APPROVED"))
            if scenario == "only_draft_architecture":
                objs.append(_arch(project.id, user_id, version=1, arch_status="DRAFT"))
            elif scenario == "only_rejected_architecture":
                objs.append(_arch(project.id, user_id, version=1, arch_status="REJECTED"))
        session.add_all(objs)
        await session.commit()


# ---------------------------------------------------------------------------
# DB read helpers
# ---------------------------------------------------------------------------

async def _query_plans(project_id):
    async with async_session_maker() as session:
        result = await session.execute(
            select(ProjectPlan).filter(ProjectPlan.project_id == project_id)
        )
        return list(result.scalars().all())


async def _query_generations(project_id):
    async with async_session_maker() as session:
        result = await session.execute(
            select(ProjectPlanGeneration).filter(
                ProjectPlanGeneration.project_id == project_id
            )
        )
        return list(result.scalars().all())


async def _get_plan(plan_id):
    async with async_session_maker() as session:
        return await session.get(ProjectPlan, uuid.UUID(plan_id))


async def _count_artifacts(project_id):
    async with async_session_maker() as session:
        milestone_result = await session.execute(
            select(ProjectMilestone)
            .join(ProjectPlan, ProjectMilestone.plan_id == ProjectPlan.id)
            .filter(ProjectPlan.project_id == project_id)
        )
        epic_result = await session.execute(
            select(ProjectEpic)
            .join(ProjectPlan, ProjectEpic.plan_id == ProjectPlan.id)
            .filter(ProjectPlan.project_id == project_id)
        )
        task_result = await session.execute(
            select(ProjectTask)
            .join(ProjectPlan, ProjectTask.plan_id == ProjectPlan.id)
            .filter(ProjectPlan.project_id == project_id)
        )
        dep_result = await session.execute(
            select(ProjectTaskDependency)
            .join(ProjectPlan, ProjectTaskDependency.plan_id == ProjectPlan.id)
            .filter(ProjectPlan.project_id == project_id)
        )
        return (
            len(milestone_result.scalars().all()),
            len(epic_result.scalars().all()),
            len(task_result.scalars().all()),
            len(dep_result.scalars().all()),
        )


def _invoke_generate(client, headers, proj_id, user_request="Focus on MVP scope"):
    return client.post(
        f"/api/v1/projects/{proj_id}/plans/generate",
        json={"project_id": proj_id, "user_request": user_request},
        headers=headers,
    )


def _plan_signature(body: dict) -> tuple:
    ordered_milestones = tuple(
        (m["milestone_code"], tuple(
            (e["epic_code"], tuple(t["task_code"] for t in e["tasks"]))
            for e in sorted(m["epics"], key=lambda x: x["order_index"])
        ))
        for m in sorted(body["milestones"], key=lambda x: x["order_index"])
    )
    return body["id"], body["version"], ordered_milestones


def _requirement_codes(body: dict) -> set:
    codes = set()
    for milestone in body["milestones"]:
        for r in milestone.get("requirements", []):
            codes.add(r["requirement_code"])
        for epic in milestone.get("epics", []):
            for r in epic.get("requirements", []):
                codes.add(r["requirement_code"])
            for task in epic.get("tasks", []):
                for r in task.get("requirements", []):
                    codes.add(r["requirement_code"])
    return codes


def _architecture_codes(body: dict) -> dict:
    comps, apis, entities = set(), set(), set()
    for milestone in body["milestones"]:
        for epic in milestone.get("epics", []):
            for task in epic.get("tasks", []):
                for c in task.get("components", []):
                    comps.add(c["component_code"])
                for a in task.get("apis", []):
                    apis.add(a["api_code"])
                for e in task.get("data_entities", []):
                    entities.add(e["entity_code"])
    return {"components": comps, "apis": apis, "data_entities": entities}


# ---------------------------------------------------------------------------
# STEP 2/3 — Full E2E lifecycle: generation -> persistence -> audit -> reads
# ---------------------------------------------------------------------------

def test_e2e_generate_persists_plan_links_audit_via_api(client: TestClient):
    email = f"e2e_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "E2E Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)

    asyncio.run(_seed_full_context(uuid.UUID(proj_id)))

    res = _invoke_generate(client, headers, proj_id)
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["project_id"] == proj_id
    assert body["version"] == 1
    assert body["status"] == "DRAFT"
    assert body["source"] == "AI_GENERATED"
    assert len(body["milestones"]) >= 1
    assert len(body["dependencies"]) >= 1

    plan_id = body["id"]
    plans = asyncio.run(_query_plans(uuid.UUID(proj_id)))
    assert len(plans) == 1
    assert plans[0].version == 1
    assert plans[0].status == "DRAFT"

    generations = asyncio.run(_query_generations(uuid.UUID(proj_id)))
    assert len(generations) == 1
    gen = generations[0]
    assert gen.status == "GENERATED"
    assert gen.plan_id is not None
    assert str(gen.plan_id) == plan_id

    counts = asyncio.run(_count_artifacts(uuid.UUID(proj_id)))
    assert counts[0] >= 1, "milestones"
    assert counts[1] >= 1, "epics"
    assert counts[2] >= 1, "tasks"
    assert counts[3] >= 1, "dependencies"


def test_e2e_generation_audit_runtime_metadata_and_snapshot(client: TestClient):
    email = f"audit_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "Audit Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)

    asyncio.run(_seed_full_context(uuid.UUID(proj_id)))

    res = _invoke_generate(client, headers, proj_id)
    assert res.status_code == status.HTTP_200_OK
    plan_body = res.json()

    generations = asyncio.run(_query_generations(uuid.UUID(proj_id)))
    gen = generations[0]
    assert gen.status == "GENERATED"
    assert gen.completed_at is not None
    assert gen.latency_ms is not None and gen.latency_ms >= 0
    assert gen.model_provider == "mock"
    assert gen.error_code is None
    assert gen.input_payload is not None
    assert gen.input_payload["project_name"] is not None

    assert gen.approved_requirement_snapshot is not None
    snapshot_codes = {r["requirement_code"] for r in gen.approved_requirement_snapshot}
    assert {"FR-001", "FR-002"}.issubset(snapshot_codes)
    for entry in gen.approved_requirement_snapshot:
        keys = set(entry.keys())
        assert not {"password", "api_key", "secret", "token"}.intersection(keys)

    arch_snap = gen.approved_architecture_snapshot
    assert arch_snap["architecture_id"] == str(plan_body["source_architecture_id"])
    assert arch_snap["version"] == plan_body["source_architecture_version"]

    assert gen.output_payload is not None
    assert gen.output_payload["plan_title"] == plan_body["title"]


# ---------------------------------------------------------------------------
# STEP 4/14 — LLM provider failure is a safe, audited, atomic boundary
# ---------------------------------------------------------------------------

def test_llm_failure_returns_502_survives_as_failed_generation(client: TestClient):
    email = f"fail_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "Failure Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)

    asyncio.run(_seed_full_context(uuid.UUID(proj_id)))

    res = _invoke_generate(client, headers, proj_id, user_request="Trigger failure payload for testing")
    assert res.status_code == status.HTTP_502_BAD_GATEWAY
    assert "detail" in res.json()

    generations = asyncio.run(_query_generations(uuid.UUID(proj_id)))
    assert len(generations) == 1
    gen = generations[0]
    assert gen.status == "FAILED"
    assert gen.error_code == "LLMProviderError"
    assert "Simulated LLM provider failure" in gen.error_message
    assert gen.plan_id is None
    assert gen.completed_at is not None
    assert gen.latency_ms is not None

    plans = asyncio.run(_query_plans(uuid.UUID(proj_id)))
    assert len(plans) == 0
    counts = asyncio.run(_count_artifacts(uuid.UUID(proj_id)))
    assert counts == (0, 0, 0, 0)


def test_failed_generation_readable_via_api_without_secrets(client: TestClient):
    email = f"failread_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "FailRead Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)

    asyncio.run(_seed_full_context(uuid.UUID(proj_id)))

    res = _invoke_generate(client, headers, proj_id, user_request="Trigger failure payload for testing")
    assert res.status_code == status.HTTP_502_BAD_GATEWAY

    generations = asyncio.run(_query_generations(uuid.UUID(proj_id)))
    gen_id = str(generations[0].id)

    read = client.get(
        f"/api/v1/projects/{proj_id}/plans/generations/{gen_id}",
        headers=headers,
    )
    assert read.status_code == status.HTTP_200_OK
    body = read.json()
    assert body["status"] == "FAILED"
    assert body["error_code"] == "LLMProviderError"
    assert "Simulated LLM provider failure" in body["error_message"]
    assert body["plan_id"] is None

    for forbidden in ("input_payload", "output_payload", "approved_requirement_snapshot",
                      "approved_architecture_snapshot"):
        assert forbidden not in body

    body_text = read.text.lower()
    for term in ("password", "secret", "credentials", "stacktrace"):
        assert term not in body_text


# ---------------------------------------------------------------------------
# STEP 5 — Source gating: all six prerequisite boundaries, no audit, no artifacts
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "scenario, expected_fragment",
    [
        ("no_requirement", "approved requirement"),
        ("only_draft_requirement", "approved requirement"),
        ("only_rejected_requirement", "approved requirement"),
        ("no_architecture", "approved architecture"),
        ("only_draft_architecture", "approved architecture"),
        ("only_rejected_architecture", "approved architecture"),
    ],
)
def test_source_gating_blocks_generation_without_side_effects(
    client: TestClient, scenario: str, expected_fragment: str
):
    email = f"gate_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "Gate Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)

    asyncio.run(_seed_gating_context(uuid.UUID(proj_id), scenario))

    res = _invoke_generate(client, headers, proj_id)
    assert res.status_code == status.HTTP_400_BAD_REQUEST
    assert expected_fragment in res.json()["detail"].lower()

    generations = asyncio.run(_query_generations(uuid.UUID(proj_id)))
    assert len(generations) == 0, "gating must happen before the generation audit record"
    plans = asyncio.run(_query_plans(uuid.UUID(proj_id)))
    assert len(plans) == 0


# ---------------------------------------------------------------------------
# STEP 6/12 — Versioning: sequential generations, no silent overwrite
# ---------------------------------------------------------------------------

def test_e2e_three_sequential_generations_version_via_api(client: TestClient):
    email = f"ver_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "Version Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)

    asyncio.run(_seed_full_context(uuid.UUID(proj_id)))

    ids = []
    for expected_version in (1, 2, 3):
        res = _invoke_generate(client, headers, proj_id)
        assert res.status_code == status.HTTP_200_OK
        body = res.json()
        assert body["version"] == expected_version
        assert body["status"] == "DRAFT"
        ids.append(body["id"])

    assert len(set(ids)) == 3

    listing = client.get(f"/api/v1/projects/{proj_id}/plans", headers=headers)
    assert listing.status_code == status.HTTP_200_OK
    summaries = listing.json()
    assert [s["version"] for s in summaries] == [3, 2, 1]

    latest = client.get(f"/api/v1/projects/{proj_id}/plans/latest", headers=headers)
    assert latest.status_code == status.HTTP_200_OK
    assert latest.json()["version"] == 3
    assert latest.json()["id"] == ids[2]

    versioned = client.get(f"/api/v1/projects/{proj_id}/plans/versions/2", headers=headers)
    assert versioned.status_code == status.HTTP_200_OK
    assert versioned.json()["id"] == ids[1]

    generations = asyncio.run(_query_generations(uuid.UUID(proj_id)))
    assert len(generations) == 3
    linked = sorted((g.status, str(g.plan_id)) for g in generations)
    assert all(s == "GENERATED" and p in ids for s, p in linked)


def test_approving_lower_version_does_not_mutate_newer_version(client: TestClient):
    email = f"approve_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "Approve Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)

    asyncio.run(_seed_full_context(uuid.UUID(proj_id)))

    v1 = _invoke_generate(client, headers, proj_id).json()
    v2_id = _invoke_generate(client, headers, proj_id).json()["id"]

    assert v1["version"] == 1

    review = client.post(
        f"/api/v1/projects/{proj_id}/plans/{v1['id']}/review", headers=headers
    )
    assert review.status_code == status.HTTP_200_OK
    approve = client.post(
        f"/api/v1/projects/{proj_id}/plans/{v1['id']}/approve", headers=headers
    )
    assert approve.status_code == status.HTTP_200_OK
    assert approve.json()["status"] == "APPROVED"

    v1_plan = asyncio.run(_get_plan(v1["id"]))
    assert v1_plan.status == "APPROVED"
    assert v1_plan.approved_by is not None
    assert v1_plan.approved_at is not None

    latest = client.get(f"/api/v1/projects/{proj_id}/plans/latest", headers=headers)
    assert latest.json()["id"] == v2_id
    assert latest.json()["status"] == "DRAFT"
    assert latest.json()["version"] == 2


def test_concurrent_generations_never_duplicate_a_version(client: TestClient):
    email = f"conc_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "Concurrency Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)

    asyncio.run(_seed_full_context(uuid.UUID(proj_id)))

    async def _parallel_generate():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as ac:
            return await ac.post(
                f"/api/v1/projects/{proj_id}/plans/generate",
                json={"project_id": proj_id, "user_request": "Build MVP"},
                headers=headers,
            )

    async def _run():
        return await asyncio.gather(_parallel_generate(), _parallel_generate())

    results = asyncio.run(_run())
    statuses = sorted(r.status_code for r in results)
    assert all(s in (status.HTTP_200_OK, status.HTTP_400_BAD_REQUEST, status.HTTP_502_BAD_GATEWAY) for s in statuses)

    plans = asyncio.run(_query_plans(uuid.UUID(proj_id)))
    versions = sorted(p.version for p in plans)
    assert len(versions) == len(set(versions)), "version uniqueness must be preserved"
    assert versions == list(range(1, len(versions) + 1))
    assert 1 <= len(plans) <= 2

    for p in plans:
        read = client.get(
            f"/api/v1/projects/{proj_id}/plans/{p.id}", headers=headers
        )
        assert read.status_code == status.HTTP_200_OK


# ---------------------------------------------------------------------------
# STEP 7 — Hierarchy readback is identical across read endpoints
# ---------------------------------------------------------------------------

def test_hierarchy_readback_identical_across_endpoints(client: TestClient):
    email = f"readback_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "Readback Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)

    asyncio.run(_seed_full_context(uuid.UUID(proj_id)))

    gen_body = _invoke_generate(client, headers, proj_id).json()
    plan_id = gen_body["id"]
    signature_from_generate = _plan_signature(gen_body)

    by_id = client.get(f"/api/v1/projects/{proj_id}/plans/{plan_id}", headers=headers)
    assert by_id.status_code == status.HTTP_200_OK

    latest = client.get(f"/api/v1/projects/{proj_id}/plans/latest", headers=headers)
    assert latest.status_code == status.HTTP_200_OK

    by_version = client.get(f"/api/v1/projects/{proj_id}/plans/versions/1", headers=headers)
    assert by_version.status_code == status.HTTP_200_OK

    for endpoint_body in (by_id.json(), latest.json(), by_version.json()):
        assert _plan_signature(endpoint_body) == signature_from_generate

    listing = client.get(f"/api/v1/projects/{proj_id}/plans", headers=headers)
    summary = listing.json()[0]
    assert summary["id"] == plan_id
    assert summary["version"] == 1
    assert "milestones" not in summary


# ---------------------------------------------------------------------------
# STEP 8 — Traceability: every reference resolves to an approved same-project source
# ---------------------------------------------------------------------------

def test_requirement_traceability_references_approved_sources_only(client: TestClient):
    email = f"trace_req_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "TraceReq Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)

    asyncio.run(_seed_full_context(uuid.UUID(proj_id)))

    body = _invoke_generate(client, headers, proj_id).json()
    codes = _requirement_codes(body)
    assert len(codes) >= 1, "at least one requirement mapping must be persisted"
    assert codes.issubset({"FR-001", "FR-002"}), "no dangling or foreign requirement refs"


def test_architecture_traceability_references_approved_architecture_only(client: TestClient):
    email = f"trace_arch_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "TraceArch Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)

    asyncio.run(_seed_full_context(uuid.UUID(proj_id)))

    body = _invoke_generate(client, headers, proj_id).json()
    refs = _architecture_codes(body)
    assert refs["components"] | refs["apis"] | refs["data_entities"], "no arch refs persisted"
    assert refs["components"].issubset({"CMP-001", "CMP-002", "CMP-003"})
    assert refs["apis"].issubset({"API-001"})
    assert refs["data_entities"].issubset({"ENT-001"})
    assert len(refs["components"]) >= 1


# ---------------------------------------------------------------------------
# STEP 9 — Full lifecycle: approval and rejection flows from a generated plan
# ---------------------------------------------------------------------------

def test_full_approval_lifecycle_from_generation_e2e(client: TestClient):
    email = f"lifecycle_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "Lifecycle Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)

    asyncio.run(_seed_full_context(uuid.UUID(proj_id)))

    plan = _invoke_generate(client, headers, proj_id).json()
    plan_id = plan["id"]
    assert plan["status"] == "DRAFT"

    review = client.post(
        f"/api/v1/projects/{proj_id}/plans/{plan_id}/review", headers=headers
    )
    assert review.status_code == status.HTTP_200_OK
    assert review.json()["status"] == "IN_REVIEW"

    approve = client.post(
        f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers
    )
    assert approve.status_code == status.HTTP_200_OK
    assert approve.json()["status"] == "APPROVED"
    assert approve.json()["approved_by"] == get_my_user_id(client, headers)
    assert approve.json()["approved_at"] is not None

    for operation in ("approve", "review", "reject"):
        res = client.post(
            f"/api/v1/projects/{proj_id}/plans/{plan_id}/{operation}",
            headers=headers,
        )
        assert res.status_code == status.HTTP_409_CONFLICT, operation

    stored = asyncio.run(_get_plan(plan_id))
    assert stored.status == "APPROVED"
    assert stored.approved_by is not None
    assert stored.approved_at is not None


def test_full_rejection_lifecycle_from_generation_e2e(client: TestClient):
    email = f"reject_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "Reject Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)

    asyncio.run(_seed_full_context(uuid.UUID(proj_id)))

    plan = _invoke_generate(client, headers, proj_id).json()
    plan_id = plan["id"]
    assert plan["status"] == "DRAFT"

    review = client.post(
        f"/api/v1/projects/{proj_id}/plans/{plan_id}/review", headers=headers
    )
    assert review.status_code == status.HTTP_200_OK

    reject = client.post(
        f"/api/v1/projects/{proj_id}/plans/{plan_id}/reject", headers=headers
    )
    assert reject.status_code == status.HTTP_200_OK
    assert reject.json()["status"] == "REJECTED"
    assert reject.json()["approved_by"] is None

    for operation in ("approve", "review", "reject"):
        res = client.post(
            f"/api/v1/projects/{proj_id}/plans/{plan_id}/{operation}",
            headers=headers,
        )
        assert res.status_code == status.HTTP_409_CONFLICT, operation

    stored = asyncio.run(_get_plan(plan_id))
    assert stored.status == "REJECTED"
    assert stored.approved_by is None


# ---------------------------------------------------------------------------
# STEP 10 — Invalid plans cannot be approved; state stays IN_REVIEW
# ---------------------------------------------------------------------------

def _build_planning_result():
    return ProjectPlanningResult(
        plan_title="Integration Plan v1",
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
        assumptions=[],
        risks=[],
        ambiguities=[],
    )


async def _seed_plan_via_service(project_id, user_id):
    """Seed an approved requirement, a draft requirement, an approved
    architecture, and a valid DRAFT plan through the persistence service."""
    async with async_session_maker() as session:
        project = await session.get(Project, project_id)
        session.add(_req(project.id, "FR-001", "APPROVED"))
        session.add(_req(project.id, "FR-DRAFT", "DRAFT"))
        arch = _arch(project.id, user_id, version=1, arch_status="APPROVED")
        session.add(arch)
        await session.flush()
        session.add_all(
            [
                _component(arch.id, "CMP-001"),
                _entity(arch.id, "ENT-001"),
                _api(arch.id, "API-001"),
            ]
        )
        await session.commit()

        repo = PlanRepository()
        gen = await repo.create_generation(
            db=session,
            project_id=project_id,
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
        await session.commit()

        svc = ProjectPlanningService()
        plan = await svc.persist_project_plan(
            db=session,
            project_id=project_id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=user_id,
        )
        await session.commit()
        return str(plan.id)


async def _mutate_plan_for_invalid(plan_id, kind):
    async with async_session_maker() as session:
        plan = await session.get(ProjectPlan, uuid.UUID(plan_id))
        assert plan is not None
        plan.status = "IN_REVIEW"

        if kind == "cycle":
            result = await session.execute(
                select(ProjectTask).filter(ProjectTask.plan_id == plan.id)
            )
            tasks = list(result.scalars().all())
            t1 = next(t for t in tasks if t.task_code == "TASK-001")
            t2 = next(t for t in tasks if t.task_code == "TASK-002")
            session.add(
                ProjectTaskDependency(
                    plan_id=plan.id,
                    predecessor_task_id=t2.id,
                    successor_task_id=t1.id,
                    dependency_type="BLOCKS",
                    description="Reverse edge forming a dependency cycle.",
                )
            )

        elif kind == "req":
            task = (
                await session.execute(
                    select(ProjectTask)
                    .filter(ProjectTask.plan_id == plan.id)
                    .order_by(ProjectTask.task_code)
                    .limit(1)
                )
            ).scalars().first()
            draft = (
                await session.execute(
                    select(Requirement).filter(
                        Requirement.project_id == plan.project_id,
                        Requirement.requirement_code == "FR-DRAFT",
                    )
                )
            ).scalars().first()
            await session.refresh(task, ["requirements"])
            task.requirements.append(draft)

        elif kind == "arch":
            draft_arch = Architecture(
                id=uuid.uuid4(),
                project_id=plan.project_id,
                version=2,
                title="Draft Architecture",
                architecture_style="MICROSERVICES",
                description="Draft architecture for invalid mapping test",
                status="DRAFT",
                source="AI_GENERATED",
                created_by=None,
            )
            session.add(draft_arch)
            await session.flush()
            foreign_comp = ArchitectureComponent(
                id=uuid.uuid4(),
                architecture_id=draft_arch.id,
                component_code="CMP-X",
                name="Foreign Component",
                component_type="SERVICE",
                description="Component not in the approved architecture",
                responsibilities=["N/A"],
                technology="N/A",
                source="AI_GENERATED",
            )
            session.add(foreign_comp)
            task = (
                await session.execute(
                    select(ProjectTask)
                    .filter(ProjectTask.plan_id == plan.id)
                    .order_by(ProjectTask.task_code)
                    .limit(1)
                )
            ).scalars().first()
            await session.refresh(task, ["components"])
            task.components.append(foreign_comp)

        await session.commit()


def _assert_approve_rejected_and_reverts(client, headers, proj_id, plan_id, detail_fragment):
    res = client.post(
        f"/api/v1/projects/{proj_id}/plans/{plan_id}/approve", headers=headers
    )
    assert res.status_code == status.HTTP_409_CONFLICT
    assert detail_fragment in res.json()["detail"].lower()

    stored = asyncio.run(_get_plan(plan_id))
    assert stored.status == "IN_REVIEW"
    assert stored.approved_by is None
    assert stored.approved_at is None


def test_invalid_plan_dependency_cycle_not_approvable(client: TestClient):
    email = f"cycle_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "Cycle Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    owner_id = get_my_user_id(client, headers)

    plan_id = asyncio.run(
        _seed_plan_via_service(uuid.UUID(proj_id), uuid.UUID(owner_id))
    )
    asyncio.run(_mutate_plan_for_invalid(plan_id, "cycle"))

    _assert_approve_rejected_and_reverts(client, headers, proj_id, plan_id, "cycle")


def test_invalid_plan_unapproved_requirement_mapping_not_approvable(client: TestClient):
    email = f"badmap_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "BadMap Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    owner_id = get_my_user_id(client, headers)

    plan_id = asyncio.run(
        _seed_plan_via_service(uuid.UUID(proj_id), uuid.UUID(owner_id))
    )
    asyncio.run(_mutate_plan_for_invalid(plan_id, "req"))

    _assert_approve_rejected_and_reverts(client, headers, proj_id, plan_id, "not approved")


def test_invalid_plan_foreign_architecture_mapping_not_approvable(client: TestClient):
    email = f"badarch_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "BadArch Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)
    owner_id = get_my_user_id(client, headers)

    plan_id = asyncio.run(
        _seed_plan_via_service(uuid.UUID(proj_id), uuid.UUID(owner_id))
    )
    asyncio.run(_mutate_plan_for_invalid(plan_id, "arch"))

    _assert_approve_rejected_and_reverts(client, headers, proj_id, plan_id, "approved architecture")


# ---------------------------------------------------------------------------
# STEP 13 — Project isolation end-to-end: scoped by project, not by ownership
# ---------------------------------------------------------------------------

def test_full_flow_cannot_cross_project_boundaries(client: TestClient):
    email = f"iso_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "Isolation Owner", email)
    headers = get_headers(login_user(client, email))
    org_id, _ = create_org_and_proj(client, headers, name="IsolationA")
    proj_a = make_project(client, headers, org_id, "IsolationBProject")

    asyncio.run(_seed_full_context(uuid.UUID(proj_a)))

    gen_body = _invoke_generate(client, headers, proj_a).json()
    plan_id = gen_body["id"]
    review = client.post(
        f"/api/v1/projects/{proj_a}/plans/{plan_id}/review", headers=headers
    )
    assert review.status_code == status.HTTP_200_OK
    approve = client.post(
        f"/api/v1/projects/{proj_a}/plans/{plan_id}/approve", headers=headers
    )
    assert approve.status_code == status.HTTP_200_OK

    generations = asyncio.run(_query_generations(uuid.UUID(proj_a)))
    gen_id = str(generations[0].id)

    owner_id = get_my_user_id(client, headers)
    proj_b = make_project(client, headers, org_id, "IsolationCProject")

    assert client.get(f"/api/v1/projects/{proj_b}/plans", headers=headers).json() == []

    assert client.get(
        f"/api/v1/projects/{proj_b}/plans/latest", headers=headers
    ).status_code == status.HTTP_404_NOT_FOUND
    assert client.get(
        f"/api/v1/projects/{proj_b}/plans/versions/1", headers=headers
    ).status_code == status.HTTP_404_NOT_FOUND
    assert client.get(
        f"/api/v1/projects/{proj_b}/plans/{plan_id}", headers=headers
    ).status_code == status.HTTP_404_NOT_FOUND
    assert client.get(
        f"/api/v1/projects/{proj_b}/plans/generations/{gen_id}", headers=headers
    ).status_code == status.HTTP_404_NOT_FOUND

    for op in ("review", "approve", "reject"):
        res = client.post(
            f"/api/v1/projects/{proj_b}/plans/{plan_id}/{op}", headers=headers
        )
        assert res.status_code == status.HTTP_404_NOT_FOUND, op

    latest_a = client.get(f"/api/v1/projects/{proj_a}/plans/latest", headers=headers)
    assert latest_a.status_code == status.HTTP_200_OK
    assert latest_a.json()["status"] == "APPROVED"


# ---------------------------------------------------------------------------
# STEP 4/14 — Invalid generated output rolls back persistence, audit survives
# ---------------------------------------------------------------------------

class _BrokenMappingProvider(MockProvider):
    """MockProvider whose plan output references an unapproved requirement code."""

    async def generate_structured(self, system_instruction, user_prompt, response_schema):
        data = await super().generate_structured(
            system_instruction, user_prompt, response_schema
        )
        if response_schema.get("title") == "ProjectPlanningResult":
            data["requirement_mappings"][0]["requirement_code"] = "FR-NOPE"
            data["requirement_mappings"][1]["requirement_code"] = "FR-NOPE"
        return data


def test_invalid_generated_output_returns_400_and_rolls_back_persistence(
    client: TestClient, monkeypatch
):
    email = f"badout_{uuid.uuid4().hex[:8]}@test.com"
    create_user(client, "BadOutput Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers)

    asyncio.run(_seed_full_context(uuid.UUID(proj_id)))

    monkeypatch.setattr(
        plan_service_module, "get_llm_provider", lambda: _BrokenMappingProvider()
    )

    res = _invoke_generate(client, headers, proj_id)
    assert res.status_code == status.HTTP_400_BAD_REQUEST
    assert "unapproved requirement" in res.json()["detail"].lower()
    assert "fr-nope" in res.json()["detail"].lower()

    generations = asyncio.run(_query_generations(uuid.UUID(proj_id)))
    assert len(generations) == 1
    gen = generations[0]
    assert gen.status == "GENERATED"
    assert gen.plan_id is None
    assert gen.error_code is None

    plans = asyncio.run(_query_plans(uuid.UUID(proj_id)))
    assert len(plans) == 0, "persistence failed atomically - no plan row"
    counts = asyncio.run(_count_artifacts(uuid.UUID(proj_id)))
    assert counts == (0, 0, 0, 0), "no partial hierarchy may survive"


# ---------------------------------------------------------------------------
# STEP 11/17 — API contract: all plan operations registered in OpenAPI
# ---------------------------------------------------------------------------

def test_openapi_contract_registers_all_plan_operations(client: TestClient):
    schema = client.get("/api/v1/openapi.json").json()
    paths = schema["paths"]
    plans_prefix = "/api/v1/projects/{project_id}/plans"

    expected_operations = {
        (plans_prefix + "/generate", "post"),
        (plans_prefix, "get"),
        (plans_prefix + "/latest", "get"),
        (plans_prefix + "/versions/{version}", "get"),
        (plans_prefix + "/{plan_id}", "get"),
        (plans_prefix + "/generations/{generation_id}", "get"),
        (plans_prefix + "/{plan_id}/review", "post"),
        (plans_prefix + "/{plan_id}/approve", "post"),
        (plans_prefix + "/{plan_id}/reject", "post"),
    }
    for path, method in expected_operations:
        assert path in paths, f"missing path {path}"
        assert method in paths[path], f"missing method {method.upper()} on {path}"
        assert paths[path][method].get("tags"), f"missing tags on {method.upper()} {path}"
        assert "Plans" in paths[path][method]["tags"]

    registered = [
        (path, method)
        for path in paths
        if path.startswith(plans_prefix)
        for method in paths[path]
    ]
    assert len(registered) == 9

    generate_op = paths[plans_prefix + "/generate"]["post"]
    assert "security" in generate_op and generate_op["security"]
    assert "requestBody" in generate_op
    assert "application/json" in generate_op["responses"]["200"]["content"]

    request_schema_ref = generate_op["requestBody"]["content"]["application/json"][
        "schema"
    ]["$ref"]
    request_schema_name = request_schema_ref.rsplit("/", 1)[-1]
    component = schema["components"]["schemas"][request_schema_name]
    assert {"project_id", "user_request"}.issubset(set(component.get("required", [])))
    user_request_schema = component["properties"]["user_request"]
    assert user_request_schema.get("minLength") == 1
    assert user_request_schema.get("maxLength") == 2000

    assert "securitySchemes" in schema.get("components", {})