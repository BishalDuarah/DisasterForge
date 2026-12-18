import asyncio
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.db.session import async_session_maker
from app.models.actor import ProjectActor
from app.models.generation import RequirementGeneration
from app.models.requirement import Requirement
from app.models.use_case import UseCase
from app.models.user_story import UserStory, AcceptanceCriterion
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

def list_requirements(client: TestClient, project_id: str, headers: dict):
    resp = client.get(f"/api/v1/projects/{project_id}/requirements", headers=headers)
    assert resp.status_code == status.HTTP_200_OK
    return resp.json()

def get_requirement(client: TestClient, project_id: str, req_id: str, headers: dict):
    resp = client.get(f"/api/v1/projects/{project_id}/requirements/{req_id}", headers=headers)
    assert resp.status_code == status.HTTP_200_OK
    return resp.json()

def create_manual(client: TestClient, project_id: str, headers: dict, code: str, title="Manual", description="Manual desc", req_type="FUNCTIONAL", priority="HIGH"):
    resp = client.post(f"/api/v1/projects/{project_id}/requirements", json={"requirement_code": code, "title": title, "description": description, "requirement_type": req_type, "priority": priority}, headers=headers)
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
        from app.services import requirement as req_mod
        old_get = req_mod.get_llm_provider
        old_agent = req_mod.RequirementAnalystAgent
        req_mod.get_llm_provider = lambda: object()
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


def test_rt17_rejected_requirement_collision_preserved(client: TestClient):
    create_user(client, "Owner", "owner-rt17@example.com")
    headers = get_headers(login_user(client, "owner-rt17@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT17")
    owner_id = get_user_id(client, "owner-rt17@example.com")
    run_analysis_with_result(proj_id, owner_id, base_result())
    req = list_requirements(client, proj_id, headers)[0]
    reject(client, proj_id, req["id"], headers)
    res = run_analysis_with_result(proj_id, owner_id, base_result(reqs=[{"requirement_code":"FR-001","title":"Changed","description":"Changed","requirement_type":"FUNCTIONAL","priority":"LOW"}]))
    after = get_requirement(client, proj_id, req["id"], headers)
    assert after["status"] == "REJECTED"
    assert after["title"] != "Changed"
    assert any(c["key"] == "FR-001" and c["existing_status"] == "REJECTED" for c in res["reconciliation_summary"]["conflicts"])


def test_rt18_in_review_requirement_collision_preserved(client: TestClient):
    create_user(client, "Owner", "owner-rt18@example.com")
    headers = get_headers(login_user(client, "owner-rt18@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT18")
    owner_id = get_user_id(client, "owner-rt18@example.com")
    req = create_manual(client, proj_id, headers, "FR-100", title="Review me")
    patch_req(client, proj_id, req["id"], headers, status="IN_REVIEW")
    res = run_analysis_with_result(proj_id, owner_id, base_result(reqs=[{"requirement_code":"FR-100","title":"AI changed","description":"desc","requirement_type":"FUNCTIONAL","priority":"HIGH"}]))
    after = get_requirement(client, proj_id, req["id"], headers)
    assert after["status"] == "IN_REVIEW"
    assert after["title"] == "Review me"
    assert any(c["key"] == "FR-100" and c["existing_status"] == "IN_REVIEW" for c in res["reconciliation_summary"]["conflicts"])


def test_rt20_omitted_requirement_retained(client: TestClient):
    create_user(client, "Owner", "owner-rt20@example.com")
    headers = get_headers(login_user(client, "owner-rt20@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT20")
    owner_id = get_user_id(client, "owner-rt20@example.com")
    run_analysis_with_result(proj_id, owner_id, base_result(reqs=[
        {"requirement_code":"FR-001","title":"A","description":"A","requirement_type":"FUNCTIONAL","priority":"HIGH"},
        {"requirement_code":"FR-002","title":"B","description":"B","requirement_type":"FUNCTIONAL","priority":"HIGH"},
    ]))
    reqs = list_requirements(client, proj_id, headers)
    assert len(reqs) == 2
    res = run_analysis_with_result(proj_id, owner_id, base_result(reqs=[{"requirement_code":"FR-001","title":"A","description":"A","requirement_type":"FUNCTIONAL","priority":"HIGH"}]))
    after = list_requirements(client, proj_id, headers)
    codes = {r["requirement_code"] for r in after}
    assert "FR-002" in codes
    assert any(x["key"] == "FR-002" for x in res["reconciliation_summary"]["retained_omitted"])


def test_rt21_existing_acceptance_criteria_preserved(client: TestClient):
    create_user(client, "Owner", "owner-rt21@example.com")
    headers = get_headers(login_user(client, "owner-rt21@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT21")
    owner_id = get_user_id(client, "owner-rt21@example.com")
    run_analysis_with_result(proj_id, owner_id, base_result())
    async def _get_story():
        async with async_session_maker() as session:
            stories = list((await session.execute(select(UserStory).where(UserStory.project_id == uuid.UUID(proj_id)))).scalars().all())
            assert len(stories) == 1
            crit = list((await session.execute(select(AcceptanceCriterion).where(AcceptanceCriterion.user_story_id == stories[0].id))).scalars().all())
            return stories[0].id, [(c.id, c.criterion) for c in crit]
    story_id, crits = asyncio.run(_get_story())
    # conflicting story content should be preserved, not rewritten
    run_analysis_with_result(proj_id, owner_id, base_result(stories=[{"story_code":"US-001","title":"Changed","story":"Changed story text long enough","priority":"LOW","related_requirement_code":"FR-001","acceptance_criteria":["Different"]}]))
    async def _get_story_after():
        async with async_session_maker() as session:
            story = (await session.execute(select(UserStory).where(UserStory.id == story_id))).scalar_one()
            crit = list((await session.execute(select(AcceptanceCriterion).where(AcceptanceCriterion.user_story_id == story_id))).scalars().all())
            return story.title, [(c.id, c.criterion) for c in crit]
    title_after, crits_after = asyncio.run(_get_story_after())
    assert title_after == "SOS"
    assert crits_after == crits


def _artifact_counts(project_id: str):
    async def _q():
        async with async_session_maker() as session:
            reqs = list((await session.execute(select(Requirement).where(Requirement.project_id == uuid.UUID(project_id)))).scalars().all())
            actors = list((await session.execute(select(ProjectActor).where(ProjectActor.project_id == uuid.UUID(project_id)))).scalars().all())
            ucs = list((await session.execute(select(UseCase).where(UseCase.project_id == uuid.UUID(project_id)))).scalars().all())
            stories = list((await session.execute(select(UserStory).where(UserStory.project_id == uuid.UUID(project_id)))).scalars().all())
            return len(reqs), len(actors), len(ucs), len(stories)
    return asyncio.run(_q())


def _generation_statuses(project_id: str):
    async def _q():
        async with async_session_maker() as session:
            rows = list((await session.execute(select(RequirementGeneration).where(RequirementGeneration.project_id == uuid.UUID(project_id)))).scalars().all())
            return [(r.status, r.error_code) for r in rows]
    return asyncio.run(_q())


def _full_state(project_id: str):
    async def _q():
        async with async_session_maker() as session:
            reqs = list((await session.execute(select(Requirement).where(Requirement.project_id == uuid.UUID(project_id)).order_by(Requirement.requirement_code))).scalars().all())
            actors = list((await session.execute(select(ProjectActor).where(ProjectActor.project_id == uuid.UUID(project_id)).order_by(ProjectActor.name))).scalars().all())
            ucs = list((await session.execute(select(UseCase).where(UseCase.project_id == uuid.UUID(project_id)).order_by(UseCase.use_case_code))).scalars().all())
            stories = list((await session.execute(select(UserStory).where(UserStory.project_id == uuid.UUID(project_id)).order_by(UserStory.story_code))).scalars().all())
            req_state = [(str(r.id), r.requirement_code, r.title, r.description, r.requirement_type, r.priority, r.status, r.source, str(r.created_by), str(r.approved_by), str(r.approved_at)) for r in reqs]
            actor_state = [(str(a.id), a.name, a.description, a.actor_type, a.source) for a in actors]
            uc_state = []
            for uc in ucs:
                links = sorted(r.requirement_code for r in uc.requirements)
                uc_state.append((str(uc.id), uc.use_case_code, uc.title, uc.description, uc.priority, str(uc.actor_id), tuple(links)))
            story_state = []
            for s in stories:
                crit = sorted((str(c.id), c.criterion, c.order_index) for c in (s.acceptance_criteria or []))
                story_state.append((str(s.id), s.story_code, s.title, s.story, s.priority, str(s.requirement_id), tuple(crit)))
            return {
                "requirements": req_state,
                "actors": actor_state,
                "use_cases": uc_state,
                "user_stories": story_state,
                "generation_count": len(list((await session.execute(select(RequirementGeneration).where(RequirementGeneration.project_id == uuid.UUID(project_id)))).scalars().all())),
            }
    return asyncio.run(_q())


def test_rt22_duplicate_ai_output_rejected_before_mutation(client: TestClient):
    create_user(client, "Owner", "owner-rt22@example.com")
    headers = get_headers(login_user(client, "owner-rt22@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT22")
    owner_id = get_user_id(client, "owner-rt22@example.com")

    run_analysis_with_result(proj_id, owner_id, base_result())
    before = _full_state(proj_id)
    assert len(before["requirements"]) == 1
    assert len(before["actors"]) == 1
    assert len(before["use_cases"]) == 1
    assert len(before["user_stories"]) == 1

    duplicate_results = [
        base_result(reqs=[
            {"requirement_code":"FR-001","title":"A","description":"A","requirement_type":"FUNCTIONAL","priority":"HIGH"},
            {"requirement_code":"FR-001","title":"B","description":"B","requirement_type":"FUNCTIONAL","priority":"LOW"},
        ]),
        base_result(actors=[
            {"name":"Citizen","description":"Reports incidents","actor_type":"HUMAN"},
            {"name":"Citizen","description":"Duplicate actor","actor_type":"HUMAN"},
        ]),
        base_result(use_cases=[
            {"use_case_code":"UC-001","title":"Report","description":"Report incident","priority":"HIGH","actor_name":"Citizen","related_requirement_codes":["FR-001"]},
            {"use_case_code":"UC-001","title":"Duplicate","description":"Duplicate use case","priority":"LOW","actor_name":"Citizen","related_requirement_codes":["FR-001"]},
        ]),
        base_result(stories=[
            {"story_code":"US-001","title":"SOS","story":"As a citizen I want to submit SOS so that help arrives","priority":"HIGH","related_requirement_code":"FR-001","acceptance_criteria":["Can submit"]},
            {"story_code":"US-001","title":"Duplicate","story":"Duplicate user story with valid length","priority":"LOW","related_requirement_code":"FR-001","acceptance_criteria":["Duplicate"]},
        ]),
    ]

    for result_data in duplicate_results:
        with pytest.raises(ValueError):
            run_analysis_with_result(proj_id, owner_id, result_data)
        assert _full_state(proj_id) == before

    gens = _generation_statuses(proj_id)
    assert len(gens) == 1 + len(duplicate_results)
    assert gens[0] == ("GENERATED", None)
    assert all(status == "FAILED" and error_code == "ValueError" for status, error_code in gens[1:])



def test_rt27_repeated_identical_ai_output_is_idempotent(client: TestClient):
    create_user(client, "Owner", "owner-rt27@example.com")
    headers = get_headers(login_user(client, "owner-rt27@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT27")
    owner_id = get_user_id(client, "owner-rt27@example.com")
    run_analysis_with_result(proj_id, owner_id, base_result())
    before = list_requirements(client, proj_id, headers)
    res = run_analysis_with_result(proj_id, owner_id, base_result())
    after = list_requirements(client, proj_id, headers)
    assert [(r["id"], r["title"], r["description"], r["status"], r["source"]) for r in before] == [(r["id"], r["title"], r["description"], r["status"], r["source"]) for r in after]
    assert len(res["reconciliation_summary"]["created"]) == 0
