import asyncio
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.db.session import async_session_maker
from app.models.actor import ProjectActor
from app.models.requirement import Requirement
from app.models.use_case import UseCase, use_case_requirements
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


def test_rt07_approved_code_collision_reported_no_overwrite(client: TestClient):
    create_user(client, "Owner", "owner-rt7@example.com")
    headers = get_headers(login_user(client, "owner-rt7@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT7")
    owner_id = get_user_id(client, "owner-rt7@example.com")
    run_analysis_with_result(proj_id, owner_id, base_result())
    req = list_requirements(client, proj_id, headers)[0]
    approved = approve(client, proj_id, req["id"], headers)
    res = run_analysis_with_result(proj_id, owner_id, base_result(reqs=[{"requirement_code":"FR-001","title":"Different","description":"Different","requirement_type":"FUNCTIONAL","priority":"LOW"}]))
    after = get_requirement(client, proj_id, req["id"], headers)
    assert after["title"] == approved["title"]
    assert after["status"] == "APPROVED"
    conflicts = res["reconciliation_summary"]["conflicts"]
    assert any(c["artifact_type"] == "requirement" and c["key"] == "FR-001" and c["resolution"] == "preserved_existing" for c in conflicts)


def test_rt08_relationship_integrity_preserved(client: TestClient):
    create_user(client, "Owner", "owner-rt8@example.com")
    headers = get_headers(login_user(client, "owner-rt8@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT8")
    owner_id = get_user_id(client, "owner-rt8@example.com")
    run_analysis_with_result(proj_id, owner_id, base_result())
    before = list_requirements(client, proj_id, headers)[0]
    run_analysis_with_result(proj_id, owner_id, base_result())
    after = list_requirements(client, proj_id, headers)[0]
    assert after["id"] == before["id"]
    # use case/story still present
    ucs = client.get(f"/api/v1/projects/{proj_id}/requirements-metadata/use-cases", headers=headers).json()
    stories = client.get(f"/api/v1/projects/{proj_id}/requirements-metadata/user-stories", headers=headers).json()
    assert len(ucs) >= 1
    assert len(stories) >= 1


def test_rt09_omitted_use_case_story_preserved(client: TestClient):
    create_user(client, "Owner", "owner-rt9@example.com")
    headers = get_headers(login_user(client, "owner-rt9@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT9")
    owner_id = get_user_id(client, "owner-rt9@example.com")
    run_analysis_with_result(proj_id, owner_id, base_result())
    omitted = base_result()
    omitted["use_cases"] = []
    omitted["user_stories"] = []
    run_analysis_with_result(proj_id, owner_id, omitted)
    ucs = client.get(f"/api/v1/projects/{proj_id}/requirements-metadata/use-cases", headers=headers).json()
    stories = client.get(f"/api/v1/projects/{proj_id}/requirements-metadata/user-stories", headers=headers).json()
    assert any(u["use_case_code"] == "UC-001" for u in ucs)
    assert any(s["story_code"] == "US-001" for s in stories)


def test_rt11_llm_failure_preserves_existing_requirements(client: TestClient):
    create_user(client, "Owner", "owner-rt11@example.com")
    headers = get_headers(login_user(client, "owner-rt11@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT11")
    owner_id = get_user_id(client, "owner-rt11@example.com")
    run_analysis_with_result(proj_id, owner_id, base_result())
    before = list_requirements(client, proj_id, headers)
    resp = client.post(f"/api/v1/projects/{proj_id}/requirements/analyze", json={"description": "Trigger failure payload"}, headers=headers)
    assert resp.status_code == status.HTTP_502_BAD_GATEWAY
    after = list_requirements(client, proj_id, headers)
    assert [(r["id"], r["requirement_code"]) for r in before] == [(r["id"], r["requirement_code"]) for r in after]


def test_rt14_project_isolation_regeneration(client: TestClient):
    create_user(client, "Owner A", "owner-a-rt14@example.com")
    headers_a = get_headers(login_user(client, "owner-a-rt14@example.com"))
    _, proj_a = create_org_and_proj(client, headers_a, "RTA")
    owner_a = get_user_id(client, "owner-a-rt14@example.com")
    create_user(client, "Owner B", "owner-b-rt14@example.com")
    headers_b = get_headers(login_user(client, "owner-b-rt14@example.com"))
    _, proj_b = create_org_and_proj(client, headers_b, "RTB")
    owner_b = get_user_id(client, "owner-b-rt14@example.com")
    run_analysis_with_result(proj_a, owner_a, base_result(reqs=[{"requirement_code":"FR-001","title":"A","description":"A","requirement_type":"FUNCTIONAL","priority":"HIGH"}], use_cases=[], stories=[]))
    run_analysis_with_result(proj_b, owner_b, base_result(reqs=[{"requirement_code":"FR-001","title":"B","description":"B","requirement_type":"FUNCTIONAL","priority":"HIGH"}], use_cases=[], stories=[]))
    before_a = list_requirements(client, proj_a, headers_a)[0]
    before_b = list_requirements(client, proj_b, headers_b)[0]
    run_analysis_with_result(proj_a, owner_a, base_result(reqs=[{"requirement_code":"FR-001","title":"A2","description":"A2","requirement_type":"FUNCTIONAL","priority":"LOW"}]))
    a = list_requirements(client, proj_a, headers_a)[0]
    b = list_requirements(client, proj_b, headers_b)[0]
    assert a["id"] == before_a["id"]
    assert a["title"] == "A2"
    assert b["id"] == before_b["id"]
    assert b["title"] == "B"


def test_rt15_api_compatibility_analyze_response_shape(client: TestClient):
    create_user(client, "Owner", "owner-rt15@example.com")
    headers = get_headers(login_user(client, "owner-rt15@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT15")
    resp = client.post(f"/api/v1/projects/{proj_id}/requirements/analyze", json={"description": "Citizen SOS flow"}, headers=headers)
    assert resp.status_code == status.HTTP_200_OK
    body = resp.json()
    for key in ["generation_id", "status", "agent_type", "agent_version", "prompt_version", "model_provider", "model_name", "latency_ms", "analysis"]:
        assert key in body
    assert body["status"] == "GENERATED"


def test_rt16_generation_audit_persisted(client: TestClient):
    create_user(client, "Owner", "owner-rt16@example.com")
    headers = get_headers(login_user(client, "owner-rt16@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT16")
    resp = client.post(f"/api/v1/projects/{proj_id}/requirements/analyze", json={"description": "Citizen SOS flow"}, headers=headers)
    body = resp.json()
    gens = client.get(f"/api/v1/projects/{proj_id}/requirements/generations", headers=headers).json()
    assert any(g["id"] == body["generation_id"] and g["status"] == "GENERATED" for g in gens)


def _rt19_use_case(code: str, title: str, description: str, priority: str):
    return {"use_case_code": code, "title": title, "description": description, "priority": priority, "actor_name": "Citizen", "related_requirement_codes": ["FR-001"]}


def _rt19_story(code: str, title: str, story: str, priority: str, criterion: str):
    return {"story_code": code, "title": title, "story": story, "priority": priority, "related_requirement_code": "FR-001", "acceptance_criteria": [criterion]}


def _rt19_first_result():
    return base_result(
        use_cases=[
            _rt19_use_case("UC-001", "Report", "Report incident", "HIGH"),
            _rt19_use_case("UC-002", "Second report", "Second report incident", "MEDIUM"),
        ],
        stories=[
            _rt19_story("US-001", "SOS", "As a citizen I want to submit SOS so that help arrives", "HIGH", "Can submit"),
            _rt19_story("US-002", "Status", "As a citizen I want to view status so that I know help is coming", "MEDIUM", "Can view status"),
        ],
    )


def _rt19_changed_result(case: str):
    changed_req = {"requirement_code": "FR-001", "title": "Changed", "description": "Changed", "requirement_type": "FUNCTIONAL", "priority": "LOW"}
    if case == "a_omitted":
        return base_result(reqs=[changed_req], use_cases=[], stories=[])
    if case == "b_fully_represented":
        return base_result(
            reqs=[changed_req],
            use_cases=[
                _rt19_use_case("UC-001", "Report", "Report incident", "HIGH"),
                _rt19_use_case("UC-002", "Second report", "Second report incident", "MEDIUM"),
            ],
            stories=[
                _rt19_story("US-001", "SOS", "As a citizen I want to submit SOS so that help arrives", "HIGH", "Can submit"),
                _rt19_story("US-002", "Status", "As a citizen I want to view status so that I know help is coming", "MEDIUM", "Can view status"),
            ],
        )
    if case == "c_partially_represented":
        return base_result(
            reqs=[changed_req],
            use_cases=[_rt19_use_case("UC-001", "Report", "Report incident", "HIGH")],
            stories=[_rt19_story("US-001", "SOS", "As a citizen I want to submit SOS so that help arrives", "HIGH", "Can submit")],
        )
    if case == "d_different_incoming_artifact":
        return base_result(
            reqs=[changed_req],
            use_cases=[_rt19_use_case("UC-003", "New report", "New report incident", "LOW")],
            stories=[_rt19_story("US-003", "New story", "As a citizen I want a new flow so that help arrives", "LOW", "Can use new flow")],
        )
    if case == "e_existing_metadata_conflict":
        return base_result(
            reqs=[changed_req],
            use_cases=[
                _rt19_use_case("UC-001", "Conflicting UC-001", "Conflicting use case one", "LOW"),
                _rt19_use_case("UC-002", "Conflicting UC-002", "Conflicting use case two", "LOW"),
            ],
            stories=[
                _rt19_story("US-001", "Conflicting US-001", "Conflicting story one with enough length", "LOW", "Different criterion one"),
                _rt19_story("US-002", "Conflicting US-002", "Conflicting story two with enough length", "LOW", "Different criterion two"),
            ],
        )
    raise AssertionError(f"unknown RT-19 case: {case}")


def _rt19_snapshot(project_id: str, req_id: uuid.UUID):
    async def _query():
        async with async_session_maker() as session:
            uc_links = sorted(row[0] for row in (await session.execute(
                select(UseCase.use_case_code)
                .select_from(use_case_requirements.join(UseCase, use_case_requirements.c.use_case_id == UseCase.id))
                .where(use_case_requirements.c.requirement_id == req_id)
            )).all())
            uc_titles = {row[0]: row[1] for row in (await session.execute(select(UseCase.use_case_code, UseCase.title).where(UseCase.project_id == uuid.UUID(project_id)))).all()}
            stories = list((await session.execute(select(UserStory).where(UserStory.project_id == uuid.UUID(project_id)))).scalars().all())
            story_links = {s.story_code: (str(s.requirement_id) if s.requirement_id else None) for s in stories}
            story_titles = {s.story_code: s.title for s in stories}
            criteria = {}
            for s in stories:
                rows = list((await session.execute(select(AcceptanceCriterion).where(AcceptanceCriterion.user_story_id == s.id).order_by(AcceptanceCriterion.order_index))).scalars().all())
                criteria[s.story_code] = [(str(c.id), c.criterion) for c in rows]
            return {"uc_links": uc_links, "uc_titles": uc_titles, "story_links": story_links, "story_titles": story_titles, "criteria": criteria}
    return asyncio.run(_query())


@pytest.mark.parametrize("case", [
    "a_omitted",
    "b_fully_represented",
    "c_partially_represented",
    "d_different_incoming_artifact",
    "e_existing_metadata_conflict",
])
def test_rt19_referenced_ai_draft_preserved(client: TestClient, case: str):
    create_user(client, "Owner", f"owner-rt19-{case}@example.com")
    headers = get_headers(login_user(client, f"owner-rt19-{case}@example.com"))
    _, proj_id = create_org_and_proj(client, headers, f"RT19-{case}")
    owner_id = get_user_id(client, f"owner-rt19-{case}@example.com")
    run_analysis_with_result(proj_id, owner_id, _rt19_first_result())
    reqs = list_requirements(client, proj_id, headers)
    assert len(reqs) == 1
    req = reqs[0]
    req_id = uuid.UUID(req["id"])
    before = _rt19_snapshot(proj_id, req_id)
    assert before["uc_links"] == ["UC-001", "UC-002"]
    assert before["story_links"]["US-001"] == str(req_id)
    assert before["story_links"]["US-002"] == str(req_id)

    res = run_analysis_with_result(proj_id, owner_id, _rt19_changed_result(case))
    after_reqs = list_requirements(client, proj_id, headers)
    assert len(after_reqs) == 1
    after = get_requirement(client, proj_id, req["id"], headers)
    assert after["id"] == req["id"]
    assert after["requirement_code"] == "FR-001"
    assert after["title"] == "Submit SOS"
    assert after["description"] == "Citizen submits SOS"
    assert after["requirement_type"] == "FUNCTIONAL"
    assert after["priority"] == "HIGH"
    assert after["status"] == "DRAFT"
    assert after["source"] == "AI_GENERATED"

    snapshot = _rt19_snapshot(proj_id, req_id)
    assert snapshot["uc_links"] == ["UC-001", "UC-002"]
    for code in ("UC-001", "UC-002"):
        assert snapshot["uc_titles"][code] == before["uc_titles"][code]
    for code in ("US-001", "US-002"):
        assert snapshot["story_links"][code] == str(req_id)
        assert snapshot["story_titles"][code] == before["story_titles"][code]
        assert snapshot["criteria"][code] == before["criteria"][code]

    if case == "d_different_incoming_artifact":
        assert snapshot["uc_titles"]["UC-003"] == "New report"
        assert snapshot["story_links"]["US-003"] is None
    if case == "e_existing_metadata_conflict":
        assert snapshot["uc_titles"]["UC-001"] == "Report"
        assert snapshot["uc_titles"]["UC-002"] == "Second report"
        assert snapshot["story_titles"]["US-001"] == "SOS"
        assert snapshot["story_titles"]["US-002"] == "Status"

    conflicts = res["reconciliation_summary"]["conflicts"]
    assert any(c["artifact_type"] == "requirement" and c["key"] == "FR-001" and c["reason"] == "protected_requirement_conflicts_with_ai_output" and c["resolution"] == "preserved_existing" for c in conflicts)
    if case == "d_different_incoming_artifact":
        assert any(c["artifact_type"] == "use_case" and "conflicting_requirement:FR-001" in c["reason"] for c in conflicts)
        assert any(c["artifact_type"] == "user_story" and "conflicting_requirement:FR-001" in c["reason"] for c in conflicts)
    if case == "e_existing_metadata_conflict":
        assert any(c["artifact_type"] == "use_case" and c["reason"] == "existing_use_case_conflicts_with_ai_output" for c in conflicts)
        assert any(c["artifact_type"] == "user_story" and c["reason"] == "existing_user_story_conflicts_with_ai_output" for c in conflicts)



def test_rt28_invalid_missing_related_requirement_reported(client: TestClient):
    create_user(client, "Owner", "owner-rt28@example.com")
    headers = get_headers(login_user(client, "owner-rt28@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT28")
    owner_id = get_user_id(client, "owner-rt28@example.com")
    res = run_analysis_with_result(proj_id, owner_id, base_result(use_cases=[{"use_case_code":"UC-001","title":"Report","description":"Report incident","priority":"HIGH","actor_name":"Citizen","related_requirement_codes":["FR-999"]}]))
    conflicts = res["reconciliation_summary"]["conflicts"]
    assert any("missing_related_requirement:FR-999" in c["reason"] for c in conflicts)

    async def _uc():
        async with async_session_maker() as session:
            uc = (await session.execute(select(UseCase).where(UseCase.project_id == uuid.UUID(proj_id), UseCase.use_case_code == "UC-001"))).scalar_one()
            links = list((await session.execute(select(use_case_requirements).where(use_case_requirements.c.use_case_id == uc.id))).all())
            return uc.id, len(links)
    _, link_count = asyncio.run(_uc())
    assert link_count == 0


def test_rt28_invalid_missing_actor_reported(client: TestClient):
    create_user(client, "Owner", "owner-rt28a@example.com")
    headers = get_headers(login_user(client, "owner-rt28a@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT28A")
    owner_id = get_user_id(client, "owner-rt28a@example.com")
    res = run_analysis_with_result(proj_id, owner_id, base_result(use_cases=[{"use_case_code":"UC-001","title":"Report","description":"Report incident","priority":"HIGH","actor_name":"Ghost","related_requirement_codes":["FR-001"]}]))
    conflicts = res["reconciliation_summary"]["conflicts"]
    assert any("missing_actor:Ghost" in c["reason"] for c in conflicts)

    async def _uc_actor():
        async with async_session_maker() as session:
            uc = (await session.execute(select(UseCase).where(UseCase.project_id == uuid.UUID(proj_id), UseCase.use_case_code == "UC-001"))).scalar_one()
            return uc.actor_id
    assert asyncio.run(_uc_actor()) is None


def test_rt28_cross_project_stable_keys_resolve_within_project(client: TestClient):
    create_user(client, "Owner", "owner-rt28x@example.com")
    headers = get_headers(login_user(client, "owner-rt28x@example.com"))
    _, proj_a = create_org_and_proj(client, headers, "RT28X")
    _, proj_b = create_org_and_proj(client, headers, "RT28Y")
    owner_id = get_user_id(client, "owner-rt28x@example.com")

    req_a = {"requirement_code": "FR-001", "title": "Project A requirement", "description": "A description", "requirement_type": "FUNCTIONAL", "priority": "HIGH"}
    req_b = {"requirement_code": "FR-001", "title": "Project B requirement", "description": "B description", "requirement_type": "FUNCTIONAL", "priority": "LOW"}
    uc_a = {"use_case_code": "UC-001", "title": "Report", "description": "Report incident", "priority": "HIGH", "actor_name": "Citizen", "related_requirement_codes": ["FR-001"]}
    uc_b = {"use_case_code": "UC-001", "title": "Report", "description": "Report incident", "priority": "HIGH", "actor_name": "Citizen", "related_requirement_codes": ["FR-001"]}
    us_a = {"story_code": "US-001", "title": "SOS", "story": "As a citizen I want to submit SOS so that help arrives", "priority": "HIGH", "related_requirement_code": "FR-001", "acceptance_criteria": ["Can submit"]}
    us_b = {"story_code": "US-001", "title": "SOS", "story": "As a citizen I want to submit SOS so that help arrives", "priority": "HIGH", "related_requirement_code": "FR-001", "acceptance_criteria": ["Can submit"]}

    run_analysis_with_result(proj_a, owner_id, base_result(reqs=[req_a], use_cases=[uc_a], stories=[us_a]))
    run_analysis_with_result(proj_b, owner_id, base_result(reqs=[req_b], use_cases=[uc_b], stories=[us_b]))

    second_a = base_result(
        reqs=[req_a],
        use_cases=[uc_a, {"use_case_code": "UC-002", "title": "Track", "description": "Track incident", "priority": "MEDIUM", "actor_name": "Citizen", "related_requirement_codes": ["FR-001"]}],
        stories=[us_a, {"story_code": "US-002", "title": "Track", "story": "As a citizen I want to track help so that I know status", "priority": "MEDIUM", "related_requirement_code": "FR-001", "acceptance_criteria": ["Can track"]}],
    )
    res = run_analysis_with_result(proj_a, owner_id, second_a)

    a_req = [r for r in list_requirements(client, proj_a, headers) if r["requirement_code"] == "FR-001"][0]
    b_req = [r for r in list_requirements(client, proj_b, headers) if r["requirement_code"] == "FR-001"][0]
    assert a_req["id"] != b_req["id"]
    assert a_req["title"] == "Project A requirement"
    assert b_req["title"] == "Project B requirement"

    async def _links():
        async with async_session_maker() as session:
            rows = list((await session.execute(
                select(UseCase.use_case_code, Requirement.requirement_code, Requirement.project_id)
                .select_from(use_case_requirements.join(UseCase, use_case_requirements.c.use_case_id == UseCase.id).join(Requirement, use_case_requirements.c.requirement_id == Requirement.id))
                .where(UseCase.project_id.in_([uuid.UUID(proj_a), uuid.UUID(proj_b)]))
                .order_by(UseCase.project_id, UseCase.use_case_code)
            )).all())
            return [(str(r[2]), r[0], r[1]) for r in rows]
    links = asyncio.run(_links())
    a_links = sorted((uc, rc) for pid, uc, rc in links if pid == proj_a)
    b_links = sorted((uc, rc) for pid, uc, rc in links if pid == proj_b)
    assert a_links == [("UC-001", "FR-001"), ("UC-002", "FR-001")]
    assert b_links == [("UC-001", "FR-001")]
    assert res["reconciliation_summary"]["conflicts"] == []
    create_user(client, "Owner", "owner-rt28b@example.com")
    headers = get_headers(login_user(client, "owner-rt28b@example.com"))
    _, proj_id = create_org_and_proj(client, headers, "RT28B")
    owner_id = get_user_id(client, "owner-rt28b@example.com")
    run_analysis_with_result(proj_id, owner_id, base_result())
    res = run_analysis_with_result(proj_id, owner_id, base_result(actors=[{"name":"Citizen","description":"Different actor description","actor_type":"SYSTEM"}]))

    async def _actor():
        async with async_session_maker() as session:
            actor = (await session.execute(select(ProjectActor).where(ProjectActor.project_id == uuid.UUID(proj_id), ProjectActor.name == "Citizen"))).scalar_one()
            uc = (await session.execute(select(UseCase).where(UseCase.project_id == uuid.UUID(proj_id), UseCase.use_case_code == "UC-001"))).scalar_one()
            return actor.description, actor.actor_type, uc.actor_id
    description, actor_type, uc_actor_id = asyncio.run(_actor())
    assert description == "Reports incidents"
    assert actor_type == "HUMAN"
    assert uc_actor_id is not None

    conflicts = res["reconciliation_summary"]["conflicts"]
    assert any(c["artifact_type"] == "actor" and c["key"] == "Citizen" and c["resolution"] == "preserved_existing" for c in conflicts)
    assert any("conflicting_actor:Citizen" in c["reason"] for c in conflicts)
