import asyncio
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.db.session import async_session_maker
from app.models.architecture import (
    Architecture,
    ArchitectureComponent,
    ArchitectureDataEntity,
    ArchitectureApi,
    ArchitectureDecision,
    component_requirements,
    data_entity_requirements,
    api_requirements,
    decision_requirements,
)
from app.models.plan import (
    ProjectPlan,
    ProjectTask,
    ProjectEpic,
    ProjectMilestone,
    task_requirements,
    epic_requirements,
    milestone_requirements,
)
from app.models.requirement import Requirement
from app.models.user_story import UserStory, AcceptanceCriterion
from app.models.use_case import UseCase, use_case_requirements
from app.repositories.requirement import requirement_repository
from app.services.requirement import requirement_service

settings.LLM_PROVIDER = "mock"

def create_user(client: TestClient, name: str, email: str, password: str = "password123"):
    response = client.post("/api/v1/auth/register", json={"name": name, "email": email, "password": password})
    assert response.status_code == status.HTTP_201_CREATED
    return response.json()

def login_user(client: TestClient, email: str, password: str = "password123"):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == status.HTTP_200_OK
    return response.json()

def get_headers(token_resp):
    return {"Authorization": f"Bearer {token_resp['access_token']}"}

def get_user_id(client: TestClient, email: str) -> str:
    token = login_user(client, email)
    me = client.get("/api/v1/auth/me", headers=get_headers(token))
    return me.json()["id"]

def create_org_and_proj(client: TestClient, owner_headers, name="FloodShield"):
    org = client.post("/api/v1/organizations", json={"name": f"Org-{name}"}, headers=owner_headers).json()
    proj = client.post("/api/v1/projects", json={"name": name, "description": "Flood App", "disaster_type": "flood", "organization_id": org["id"]}, headers=owner_headers).json()
    return org["id"], proj["id"]

def analyze(client: TestClient, project_id: str, headers: dict, description: str = "Citizen SOS flow"):
    resp = client.post(f"/api/v1/projects/{project_id}/requirements/analyze", json={"description": description}, headers=headers)
    assert resp.status_code == status.HTTP_200_OK
    return resp.json()

def list_requirements(client: TestClient, project_id: str, headers: dict):
    resp = client.get(f"/api/v1/projects/{project_id}/requirements", headers=headers)
    assert resp.status_code == status.HTTP_200_OK
    return resp.json()

def get_requirement(client: TestClient, project_id: str, req_id: str, headers: dict):
    resp = client.get(f"/api/v1/projects/{project_id}/requirements/{req_id}", headers=headers)
    assert resp.status_code == status.HTTP_200_OK
    return resp.json()

def create_manual(client: TestClient, project_id: str, headers: dict, code: str, title="Manual", description="Manual desc", req_type="FUNCTIONAL", priority="HIGH", status="DRAFT"):
    resp = client.post(f"/api/v1/projects/{project_id}/requirements", json={"requirement_code": code, "title": title, "description": description, "requirement_type": req_type, "priority": priority, "status": status, "source": "HUMAN_CREATED"}, headers=headers)
    assert resp.status_code == status.HTTP_201_CREATED
    return resp.json()

def approve(client: TestClient, project_id: str, req_id: str, headers: dict):
    resp = client.post(f"/api/v1/projects/{project_id}/requirements/{req_id}/approve", headers=headers)
    assert resp.status_code == status.HTTP_200_OK
    return resp.json()

def reject(client: TestClient, project_id: str, req_id: str, headers: dict):
    resp = client.post(f"/api/v1/projects/{project_id}/requirements/{req_id}/reject", headers=headers)
    assert resp.status_code == status.HTTP_200_OK
    return resp.json()

def patch_req(client: TestClient, project_id: str, req_id: str, headers: dict, **payload):
    resp = client.patch(f"/api/v1/projects/{project_id}/requirements/{req_id}", json=payload, headers=headers)
    assert resp.status_code == status.HTTP_200_OK
    return resp.json()

class FakeAgentResult:
    def __init__(self, data):
        self._data = data
        self._metadata = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
    def model_dump(self):
        return self._data

class FakeAgent:
    identity = type("I", (), {"name": "RequirementAnalystAgent"})()
    agent_version = "test-v1"
    prompt_version = "test-p1"
    def __init__(self, result_data):
        self._result_data = result_data
    async def execute(self, _input):
        return FakeAgentResult(self._result_data)

async def _run_analysis_with_result(project_id: uuid.UUID, user_id: uuid.UUID, result_data: dict):
    async with async_session_maker() as session:
        original = requirement_service.analyze_requirements
        # monkeypatch by replacing provider/agent construction indirectly
        from app.services import requirement as req_mod
        old_get = req_mod.get_llm_provider
        req_mod.get_llm_provider = lambda: object()
        old_agent = req_mod.RequirementAnalystAgent
        req_mod.RequirementAnalystAgent = lambda provider: FakeAgent(result_data)
        try:
            return await requirement_service.analyze_requirements(session, project_id, "test request", user_id)
        finally:
            req_mod.get_llm_provider = old_get
            req_mod.RequirementAnalystAgent = old_agent

def run_analysis_with_result(project_id: str, user_id: str, result_data: dict):
    return asyncio.run(_run_analysis_with_result(uuid.UUID(project_id), uuid.UUID(user_id), result_data))

def base_result(reqs=None, actors=None, use_cases=None, stories=None):
    return {
        "actors": [{"name": "Citizen", "description": "Reports incidents", "actor_type": "HUMAN"}] if actors is None else actors,
        "functional_requirements": [{"requirement_code": "FR-001", "title": "Submit SOS", "description": "Citizen submits SOS", "requirement_type": "FUNCTIONAL", "priority": "HIGH"}] if reqs is None else reqs,
        "non_functional_requirements": [],
        "constraints": [],
        "use_cases": [{"use_case_code": "UC-001", "title": "Report", "description": "Report incident", "priority": "HIGH", "actor_name": "Citizen", "related_requirement_codes": ["FR-001"]}] if use_cases is None else use_cases,
        "user_stories": [{"story_code": "US-001", "title": "SOS", "story": "As a citizen I want to submit SOS so that help arrives", "priority": "HIGH", "related_requirement_code": "FR-001", "acceptance_criteria": ["Can submit"]}] if stories is None else stories,
        "assumptions": [],
        "ambiguities": [],
        "risks": [],
    }


def test_rt01_rt02_rt03_approved_identity_and_downstream_traceability_preserved(client: TestClient):
    create_user(client, "Owner", "owner-rt1@example.com")
    headers = get_headers(login_user(client, "owner-rt1@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT1")
    owner_id = get_user_id(client, "owner-rt1@example.com")

    first = base_result()
    run_analysis_with_result(proj_id, owner_id, first)
    req = list_requirements(client, proj_id, headers)[0]
    approved = approve(client, proj_id, req["id"], headers)

    # attach downstream traceability directly in DB across every engineering association table
    async def _attach():
        async with async_session_maker() as session:
            r = (await session.execute(select(Requirement).where(Requirement.id == uuid.UUID(approved["id"])))).scalar_one()
            arch = Architecture(project_id=uuid.UUID(proj_id), version=1, title="A", description="D", architecture_style="MODULAR_MONOLITH", status="APPROVED", source="HUMAN_CREATED")
            session.add(arch)
            await session.flush()
            comp = ArchitectureComponent(architecture_id=arch.id, component_code="CMP-001", name="C", component_type="BACKEND", description="d", responsibilities=["r"], technology="FastAPI", source="HUMAN_CREATED")
            session.add(comp)
            entity = ArchitectureDataEntity(architecture_id=arch.id, entity_code="ENT-001", name="E", description="d", attributes={"id": "uuid"}, source="HUMAN_CREATED")
            session.add(entity)
            api = ArchitectureApi(architecture_id=arch.id, api_code="API-001", name="A", method="GET", path="/x", description="d", request_schema=None, response_schema=None, authentication_required=True, source="HUMAN_CREATED")
            session.add(api)
            decision = ArchitectureDecision(architecture_id=arch.id, decision_code="ADR-001", title="D", context="c", decision="d", rationale="r", alternatives="a", consequences="c", source="HUMAN_CREATED")
            session.add(decision)
            await session.flush()
            await session.execute(component_requirements.insert().values(component_id=comp.id, requirement_id=r.id))
            await session.execute(data_entity_requirements.insert().values(data_entity_id=entity.id, requirement_id=r.id))
            await session.execute(api_requirements.insert().values(api_id=api.id, requirement_id=r.id))
            await session.execute(decision_requirements.insert().values(decision_id=decision.id, requirement_id=r.id))
            plan = ProjectPlan(project_id=uuid.UUID(proj_id), version=1, title="P", description="D", status="APPROVED", source="HUMAN_CREATED", source_architecture_id=arch.id, source_architecture_version=1)
            session.add(plan)
            await session.flush()
            milestone = ProjectMilestone(plan_id=plan.id, milestone_code="MS-001", name="M", description="D", order_index=1, target_description="T", source="HUMAN_CREATED")
            session.add(milestone)
            await session.flush()
            epic = ProjectEpic(plan_id=plan.id, milestone_id=milestone.id, epic_code="EPC-001", name="E", description="D", priority="HIGH", order_index=1, source="HUMAN_CREATED")
            session.add(epic)
            await session.flush()
            task = ProjectTask(plan_id=plan.id, epic_id=epic.id, task_code="TSK-001", title="T", description="D", task_type="BACKEND", priority="HIGH", status="TODO", estimated_effort=1.0, effort_unit="DAYS", order_index=1, source="HUMAN_CREATED")
            session.add(task)
            await session.flush()
            await session.execute(task_requirements.insert().values(task_id=task.id, requirement_id=r.id))
            await session.execute(epic_requirements.insert().values(epic_id=epic.id, requirement_id=r.id))
            await session.execute(milestone_requirements.insert().values(milestone_id=milestone.id, requirement_id=r.id))
            await session.commit()
            return {k: str(v) for k, v in {"comp": comp.id, "entity": entity.id, "api": api.id, "decision": decision.id, "task": task.id, "epic": epic.id, "milestone": milestone.id}.items()}
    ids = asyncio.run(_attach())

    # regenerate with conflicting content for same code
    changed = base_result(reqs=[{"requirement_code": "FR-001", "title": "CHANGED", "description": "CHANGED DESC", "requirement_type": "FUNCTIONAL", "priority": "LOW"}])
    res = run_analysis_with_result(proj_id, owner_id, changed)

    after = get_requirement(client, proj_id, approved["id"], headers)
    assert after["id"] == approved["id"]
    assert after["requirement_code"] == "FR-001"
    assert after["title"] == approved["title"]
    assert after["description"] == approved["description"]
    assert after["status"] == "APPROVED"
    assert after["approved_by"] == approved["approved_by"]
    assert after["approved_at"] == approved["approved_at"]

    async def _assert_links():
        async with async_session_maker() as session:
            checks = {
                "component": component_requirements.c.component_id,
                "entity": data_entity_requirements.c.data_entity_id,
                "api": api_requirements.c.api_id,
                "decision": decision_requirements.c.decision_id,
                "task": task_requirements.c.task_id,
                "epic": epic_requirements.c.epic_id,
                "milestone": milestone_requirements.c.milestone_id,
            }
            tables = {
                "component": component_requirements,
                "entity": data_entity_requirements,
                "api": api_requirements,
                "decision": decision_requirements,
                "task": task_requirements,
                "epic": epic_requirements,
                "milestone": milestone_requirements,
            }
            for key, table in tables.items():
                row = (await session.execute(select(table).where(checks[key] == uuid.UUID(ids[key])))).first()
                assert row is not None, key
                assert str(row.requirement_id) == approved["id"], key
    asyncio.run(_assert_links())

    # conflict recorded
    out = res["reconciliation_summary"]
    assert any(c["artifact_type"] == "requirement" and c["key"] == "FR-001" for c in out["conflicts"])


def test_rt04_human_created_draft_preserved(client: TestClient):
    create_user(client, "Owner", "owner-rt4@example.com")
    headers = get_headers(login_user(client, "owner-rt4@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT4")
    owner_id = get_user_id(client, "owner-rt4@example.com")
    manual = create_manual(client, proj_id, headers, "FR-900", title="Human draft")
    run_analysis_with_result(proj_id, owner_id, base_result())
    after = get_requirement(client, proj_id, manual["id"], headers)
    assert after["title"] == "Human draft"
    assert after["source"] == "HUMAN_CREATED"


def test_rt05_human_refined_ai_draft_preserved(client: TestClient):
    create_user(client, "Owner", "owner-rt5@example.com")
    headers = get_headers(login_user(client, "owner-rt5@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT5")
    owner_id = get_user_id(client, "owner-rt5@example.com")
    run_analysis_with_result(proj_id, owner_id, base_result())
    req = list_requirements(client, proj_id, headers)[0]
    patched = patch_req(client, proj_id, req["id"], headers, title="Refined title")
    assert patched["source"] == "AI_REFINED"
    run_analysis_with_result(proj_id, owner_id, base_result(reqs=[{"requirement_code":"FR-001","title":"AI overwrite","description":"desc","requirement_type":"FUNCTIONAL","priority":"HIGH"}]))
    after = get_requirement(client, proj_id, req["id"], headers)
    assert after["title"] == "Refined title"
    assert after["source"] == "AI_REFINED"


def test_rt06_ai_draft_reconciled_in_place(client: TestClient):
    create_user(client, "Owner", "owner-rt6@example.com")
    headers = get_headers(login_user(client, "owner-rt6@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT6")
    owner_id = get_user_id(client, "owner-rt6@example.com")

    run_analysis_with_result(proj_id, owner_id, base_result(use_cases=[], stories=[]))
    reqs = list_requirements(client, proj_id, headers)
    assert len(reqs) == 1
    req = reqs[0]
    req_id = uuid.UUID(req["id"])

    async def _assert_no_deps():
        async with async_session_maker() as session:
            uc_links = list((await session.execute(select(use_case_requirements).where(use_case_requirements.c.requirement_id == req_id))).all())
            story_links = list((await session.execute(select(UserStory).where(UserStory.requirement_id == req_id))).all())
            return len(uc_links), len(story_links)
    assert asyncio.run(_assert_no_deps()) == (0, 0)

    res = run_analysis_with_result(proj_id, owner_id, base_result(reqs=[{"requirement_code":"FR-001","title":"Updated","description":"Updated desc","requirement_type":"FUNCTIONAL","priority":"MEDIUM"}]))
    after_reqs = list_requirements(client, proj_id, headers)
    assert len(after_reqs) == 1
    after = get_requirement(client, proj_id, req["id"], headers)
    assert after["id"] == req["id"]
    assert after["requirement_code"] == "FR-001"
    assert after["title"] == "Updated"
    assert after["description"] == "Updated desc"
    assert after["priority"] == "MEDIUM"
    assert after["status"] == "DRAFT"
    assert after["source"] == "AI_GENERATED"
    assert after["created_by"] == req["created_by"]
    assert after["created_at"] == req["created_at"]

    summary = res["reconciliation_summary"]
    assert any(item["artifact_type"] == "requirement" and item["key"] == "FR-001" for item in summary["updated"])
    assert not any(item["artifact_type"] == "requirement" and item["key"] == "FR-001" for item in summary["conflicts"])
    assert any(item["artifact_type"] == "use_case" and item["key"] == "UC-001" for item in summary["created"])
    assert any(item["artifact_type"] == "user_story" and item["key"] == "US-001" for item in summary["created"])

    async def _assert_new_valid_metadata_refs():
        async with async_session_maker() as session:
            uc_links = list((await session.execute(select(use_case_requirements).where(use_case_requirements.c.requirement_id == req_id))).all())
            story = (await session.execute(select(UserStory).where(UserStory.project_id == uuid.UUID(proj_id), UserStory.story_code == "US-001"))).scalar_one()
            return len(uc_links), story.requirement_id
    uc_count, story_req_id = asyncio.run(_assert_new_valid_metadata_refs())
    assert uc_count == 1
    assert story_req_id == req_id
