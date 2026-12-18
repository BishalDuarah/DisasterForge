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
from app.models.use_case import UseCase, use_case_requirements
from app.models.user_story import UserStory, AcceptanceCriterion
from app.repositories.requirement import requirement_repository
from app.schemas.requirement import RequirementCreate, RequirementUpdate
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


def setup_project(client: TestClient, name: str, email: str):
    create_user(client, "Owner", email)
    headers = get_headers(login_user(client, email))
    _, proj_id = create_org_and_proj(client, headers, name)
    owner_id = get_user_id(client, email)
    return headers, proj_id, owner_id


def list_requirements(client: TestClient, project_id: str, headers: dict):
    resp = client.get(f"/api/v1/projects/{project_id}/requirements", headers=headers)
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


class GateController:
    def __init__(self, slots: int):
        self.arrived = [asyncio.Event() for _ in range(slots)]
        self.release = [asyncio.Event() for _ in range(slots)]
        self.tasks = {}
        self.next_index = 0

    def assign(self) -> int:
        index = self.next_index
        self.next_index += 1
        return index


class GatedAgent(FakeAgent):
    def __init__(self, controller: GateController, result_data):
        self._label = result_data["__gate_label"]
        super().__init__({k: v for k, v in result_data.items() if k != "__gate_label"})
        self._controller = controller

    async def execute(self, _input):
        self._controller.tasks[self._label] = asyncio.current_task()
        self._controller.arrived[self._label].set()
        await self._controller.release[self._label].wait()
        return FakeAgentResult(self._result_data)


def gated(result_data: dict, label: int) -> dict:
    tagged = dict(result_data)
    tagged["__gate_label"] = label
    return tagged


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


async def _run_single(project_id: uuid.UUID, user_id: uuid.UUID, result_data: dict, user_request: str = "test request"):
    from app.services import requirement as req_mod
    async with async_session_maker() as session:
        old_get = req_mod.get_llm_provider
        old_agent = req_mod.RequirementAnalystAgent
        req_mod.get_llm_provider = lambda: object()
        req_mod.RequirementAnalystAgent = lambda provider: FakeAgent(result_data)
        try:
            return await requirement_service.analyze_requirements(session, project_id, user_request, user_id)
        finally:
            req_mod.get_llm_provider = old_get
            req_mod.RequirementAnalystAgent = old_agent


def run_single(project_id: str, user_id: str, result_data: dict):
    return asyncio.run(_run_single(uuid.UUID(project_id), uuid.UUID(user_id), result_data))


async def _run_gated_pair(project_id: uuid.UUID, user_id: uuid.UUID, results):
    from app.services import requirement as req_mod
    controller = GateController(2)

    def make_agent(_provider):
        index = controller.assign()
        return GatedAgent(controller, results[index])

    async with async_session_maker() as session_one, async_session_maker() as session_two:
        old_get = req_mod.get_llm_provider
        old_agent = req_mod.RequirementAnalystAgent
        req_mod.get_llm_provider = lambda: object()
        req_mod.RequirementAnalystAgent = make_agent
        try:
            pending = [
                asyncio.create_task(requirement_service.analyze_requirements(session_one, project_id, "pair one", user_id)),
                asyncio.create_task(requirement_service.analyze_requirements(session_two, project_id, "pair two", user_id)),
            ]
            await asyncio.wait_for(controller.arrived[0].wait(), timeout=15)
            await asyncio.wait_for(controller.arrived[1].wait(), timeout=15)
            controller.release[0].set()
            outcome_one = (await asyncio.wait_for(asyncio.gather(controller.tasks[0], return_exceptions=True), timeout=30))[0]
            controller.release[1].set()
            outcome_two = (await asyncio.wait_for(asyncio.gather(controller.tasks[1], return_exceptions=True), timeout=30))[0]
            await asyncio.gather(*pending, return_exceptions=True)
            return outcome_one, outcome_two
        finally:
            req_mod.get_llm_provider = old_get
            req_mod.RequirementAnalystAgent = old_agent


async def _run_gated_single(project_id: uuid.UUID, user_id: uuid.UUID, result_data: dict, during):
    from app.services import requirement as req_mod
    controller = GateController(1)

    def make_agent(_provider):
        return GatedAgent(controller, gated(result_data, 0))

    async with async_session_maker() as session:
        old_get = req_mod.get_llm_provider
        old_agent = req_mod.RequirementAnalystAgent
        req_mod.get_llm_provider = lambda: object()
        req_mod.RequirementAnalystAgent = make_agent
        try:
            task = asyncio.create_task(requirement_service.analyze_requirements(session, project_id, "gated one", user_id))
            await asyncio.wait_for(controller.arrived[0].wait(), timeout=15)
            try:
                await during()
            finally:
                controller.release[0].set()
            return (await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), timeout=30))[0]
        finally:
            req_mod.get_llm_provider = old_get
            req_mod.RequirementAnalystAgent = old_agent


def _fetch_requirements(project_id: str):
    async def _query():
        async with async_session_maker() as session:
            rows = list((await session.execute(select(Requirement).where(Requirement.project_id == uuid.UUID(project_id)).order_by(Requirement.requirement_code))).scalars().all())
            return [(str(r.id), r.requirement_code, r.title, r.status, r.source) for r in rows]
    return asyncio.run(_query())


def _fetch_generations(project_id: str):
    async def _query():
        async with async_session_maker() as session:
            rows = list((await session.execute(select(RequirementGeneration).where(RequirementGeneration.project_id == uuid.UUID(project_id)))).scalars().all())
            return [(str(r.id), r.status, r.error_code, r.error_message) for r in rows]
    return asyncio.run(_query())


def _fetch_counts(project_id: str):
    async def _query():
        async with async_session_maker() as session:
            reqs = list((await session.execute(select(Requirement).where(Requirement.project_id == uuid.UUID(project_id)))).scalars().all())
            actors = list((await session.execute(select(ProjectActor).where(ProjectActor.project_id == uuid.UUID(project_id)))).scalars().all())
            ucs = list((await session.execute(select(UseCase).where(UseCase.project_id == uuid.UUID(project_id)))).scalars().all())
            stories = list((await session.execute(select(UserStory).where(UserStory.project_id == uuid.UUID(project_id)))).scalars().all())
            return len(reqs), len(actors), len(ucs), len(stories)
    return asyncio.run(_query())


def _fetch_full_state(project_id: str):
    async def _query():
        async with async_session_maker() as session:
            reqs = list((await session.execute(select(Requirement).where(Requirement.project_id == uuid.UUID(project_id)).order_by(Requirement.requirement_code))).scalars().all())
            actors = list((await session.execute(select(ProjectActor).where(ProjectActor.project_id == uuid.UUID(project_id)).order_by(ProjectActor.name))).scalars().all())
            ucs = list((await session.execute(select(UseCase).where(UseCase.project_id == uuid.UUID(project_id)).order_by(UseCase.use_case_code))).scalars().all())
            stories = list((await session.execute(select(UserStory).where(UserStory.project_id == uuid.UUID(project_id)).order_by(UserStory.story_code))).scalars().all())
            return {
                "requirements": [(str(r.id), r.requirement_code, r.title, r.description, r.requirement_type, r.priority, r.status, r.source) for r in reqs],
                "actors": [(str(a.id), a.name, a.description, a.actor_type, a.source) for a in actors],
                "use_cases": [(str(uc.id), uc.use_case_code, uc.title, uc.description, uc.priority, str(uc.actor_id), tuple(sorted(r.requirement_code for r in uc.requirements))) for uc in ucs],
                "user_stories": [(str(s.id), s.story_code, s.title, s.story, s.priority, str(s.requirement_id), tuple(sorted((str(c.id), c.criterion, c.order_index) for c in (s.acceptance_criteria or [])))) for s in stories],
            }
    return asyncio.run(_query())


def _fetch_use_case_links(project_id: str):
    async def _query():
        async with async_session_maker() as session:
            stmt = (
                select(UseCase.use_case_code, Requirement.requirement_code)
                .select_from(use_case_requirements.join(UseCase, use_case_requirements.c.use_case_id == UseCase.id).join(Requirement, use_case_requirements.c.requirement_id == Requirement.id))
                .where(UseCase.project_id == uuid.UUID(project_id))
                .order_by(UseCase.use_case_code, Requirement.requirement_code)
            )
            return [(row[0], row[1]) for row in (await session.execute(stmt)).all()]
    return asyncio.run(_query())


def _fetch_use_case_title(project_id: str, code: str):
    async def _query():
        async with async_session_maker() as session:
            uc = (await session.execute(select(UseCase).where(UseCase.project_id == uuid.UUID(project_id), UseCase.use_case_code == code))).scalar_one()
            return uc.title
    return asyncio.run(_query())


def _fetch_story_links(project_id: str):
    async def _query():
        async with async_session_maker() as session:
            rows = list((await session.execute(select(UserStory).where(UserStory.project_id == uuid.UUID(project_id)).order_by(UserStory.story_code))).scalars().all())
            return [(r.story_code, r.requirement_id) for r in rows]
    return asyncio.run(_query())


def test_rt10_persistence_failure_rolls_back_and_audits(client: TestClient):
    headers, proj_id, owner_id = setup_project(client, "RT10", "owner-rt10@example.com")
    seed = base_result(
        reqs=[
            {"requirement_code": "FR-001", "title": "Submit SOS", "description": "Citizen submits SOS", "requirement_type": "FUNCTIONAL", "priority": "HIGH"},
            {"requirement_code": "FR-002", "title": "Track help", "description": "Citizen tracks help", "requirement_type": "FUNCTIONAL", "priority": "MEDIUM"},
        ],
        use_cases=[{"use_case_code": "UC-001", "title": "Report", "description": "Report incident", "priority": "HIGH", "actor_name": "Citizen", "related_requirement_codes": ["FR-001"]}],
        stories=[{"story_code": "US-001", "title": "SOS", "story": "As a citizen I want to submit SOS so that help arrives", "priority": "HIGH", "related_requirement_code": "FR-001", "acceptance_criteria": ["Can submit"]}],
    )
    run_single(proj_id, owner_id, seed)
    before = _fetch_full_state(proj_id)

    second = base_result(
        reqs=[
            {"requirement_code": "FR-001", "title": "Submit SOS", "description": "Citizen submits SOS", "requirement_type": "FUNCTIONAL", "priority": "HIGH"},
            {"requirement_code": "FR-002", "title": "Track help now", "description": "Citizen tracks help live", "requirement_type": "FUNCTIONAL", "priority": "HIGH"},
        ],
        actors=[
            {"name": "Citizen", "description": "Reports incidents", "actor_type": "HUMAN"},
            {"name": "Volunteer", "description": "Responds to incidents", "actor_type": "HUMAN"},
        ],
        use_cases=[
            {"use_case_code": "UC-001", "title": "Report", "description": "Report incident", "priority": "HIGH", "actor_name": "Citizen", "related_requirement_codes": ["FR-001"]},
            {"use_case_code": "UC-002", "title": "Track", "description": "Track help", "priority": "MEDIUM", "actor_name": "Volunteer", "related_requirement_codes": ["FR-002"]},
        ],
        stories=[
            {"story_code": "US-001", "title": "SOS", "story": "As a citizen I want to submit SOS so that help arrives", "priority": "HIGH", "related_requirement_code": "FR-001", "acceptance_criteria": ["Can submit"]},
            {"story_code": "US-002", "title": "Track", "story": "As a citizen I want to track help so that I know status", "priority": "MEDIUM", "related_requirement_code": "FR-002", "acceptance_criteria": ["Can track"]},
        ],
    )

    async def _run():
        from app.services import requirement as req_mod
        original_update = requirement_repository.update_generation

        async def failing_update(*args, **kwargs):
            if kwargs.get("status") == "GENERATED":
                raise RuntimeError("injected persistence failure")
            return await original_update(*args, **kwargs)

        requirement_repository.update_generation = failing_update
        old_get = req_mod.get_llm_provider
        old_agent = req_mod.RequirementAnalystAgent
        req_mod.get_llm_provider = lambda: object()
        req_mod.RequirementAnalystAgent = lambda provider: FakeAgent(second)
        try:
            async with async_session_maker() as session:
                with pytest.raises(RuntimeError):
                    await requirement_service.analyze_requirements(session, uuid.UUID(proj_id), "inject persistence failure", uuid.UUID(owner_id))
        finally:
            req_mod.get_llm_provider = old_get
            req_mod.RequirementAnalystAgent = old_agent
            requirement_repository.update_generation = original_update

    asyncio.run(_run())

    assert _fetch_full_state(proj_id) == before
    gens = _fetch_generations(proj_id)
    assert len(gens) == 2
    assert gens[0][1] == "GENERATED"
    assert gens[1][1] == "FAILED"
    assert gens[1][2] == "RuntimeError"


def test_rt12_concurrent_regeneration_rejects_stale_result(client: TestClient):
    headers, proj_id, owner_id = setup_project(client, "RT12", "owner-rt12@example.com")

    first = base_result(reqs=[{"requirement_code": "FR-001", "title": "First generation", "description": "First description", "requirement_type": "FUNCTIONAL", "priority": "HIGH"}])
    second = base_result(reqs=[{"requirement_code": "FR-001", "title": "Second generation", "description": "Second description", "requirement_type": "FUNCTIONAL", "priority": "LOW"}])

    outcome_one, outcome_two = asyncio.run(_run_gated_pair(uuid.UUID(proj_id), uuid.UUID(owner_id), [gated(first, 0), gated(second, 1)]))

    assert outcome_one["status"] == "GENERATED"
    assert isinstance(outcome_two, ValueError)

    requirements = _fetch_requirements(proj_id)
    assert len(requirements) == 1
    assert requirements[0][2] == "First generation"

    gens = _fetch_generations(proj_id)
    assert {gen[1] for gen in gens} == {"GENERATED", "FAILED"}
    failed = [gen for gen in gens if gen[1] == "FAILED"][0]
    assert failed[2] == "ValueError"
    assert "Stale" in (failed[3] or "")


def test_rt13_concurrent_approval_aborts_stale_regeneration(client: TestClient):
    headers, proj_id, owner_id = setup_project(client, "RT13", "owner-rt13@example.com")
    run_single(proj_id, owner_id, base_result())
    req = list_requirements(client, proj_id, headers)[0]

    async def approve_during():
        async with async_session_maker() as session:
            await requirement_service.approve_requirement(session, uuid.UUID(proj_id), uuid.UUID(req["id"]), uuid.UUID(owner_id))

    changed = base_result(reqs=[{"requirement_code": "FR-001", "title": "AI overwrite", "description": "AI overwrite", "requirement_type": "FUNCTIONAL", "priority": "LOW"}])
    outcome = asyncio.run(_run_gated_single(uuid.UUID(proj_id), uuid.UUID(owner_id), changed, approve_during))

    assert isinstance(outcome, ValueError)
    requirements = _fetch_requirements(proj_id)
    assert len(requirements) == 1
    assert requirements[0][1] == "FR-001"
    assert requirements[0][2] == "Submit SOS"
    assert requirements[0][3] == "APPROVED"
    assert any(gen[1] == "FAILED" and gen[2] == "ValueError" for gen in _fetch_generations(proj_id))


def test_rt23_concurrent_manual_create_aborts_stale_regeneration(client: TestClient):
    headers, proj_id, owner_id = setup_project(client, "RT23", "owner-rt23@example.com")
    run_single(proj_id, owner_id, base_result())

    async def create_during():
        async with async_session_maker() as session:
            await requirement_service.create_manual_requirement(
                session,
                uuid.UUID(proj_id),
                RequirementCreate(requirement_code="FR-HUMAN", title="Human requirement", description="Human description", requirement_type="FUNCTIONAL", priority="HIGH"),
                uuid.UUID(owner_id),
            )

    changed = base_result(reqs=[{"requirement_code": "FR-001", "title": "AI overwrite", "description": "AI overwrite", "requirement_type": "FUNCTIONAL", "priority": "LOW"}])
    outcome = asyncio.run(_run_gated_single(uuid.UUID(proj_id), uuid.UUID(owner_id), changed, create_during))

    assert isinstance(outcome, ValueError)
    requirements = _fetch_requirements(proj_id)
    codes = {r[1] for r in requirements}
    assert codes == {"FR-001", "FR-HUMAN"}
    human = [r for r in requirements if r[1] == "FR-HUMAN"][0]
    assert human[2] == "Human requirement"
    assert human[4] == "HUMAN_CREATED"
    assert any(gen[1] == "FAILED" and gen[2] == "ValueError" for gen in _fetch_generations(proj_id))


def test_rt24_concurrent_manual_creation_with_ai_code_collision_aborts_stale_regeneration(client: TestClient):
    headers, proj_id, owner_id = setup_project(client, "RT24", "owner-rt24@example.com")

    async def create_during():
        async with async_session_maker() as session:
            await requirement_service.create_manual_requirement(
                session,
                uuid.UUID(proj_id),
                RequirementCreate(requirement_code="FR-001", title="Manual FR-001", description="Manual requirement", requirement_type="FUNCTIONAL", priority="HIGH"),
                uuid.UUID(owner_id),
            )

    changed = base_result(reqs=[{"requirement_code": "FR-001", "title": "AI FR-001", "description": "AI requirement", "requirement_type": "FUNCTIONAL", "priority": "LOW"}])
    outcome = asyncio.run(_run_gated_single(uuid.UUID(proj_id), uuid.UUID(owner_id), changed, create_during))

    assert isinstance(outcome, ValueError)
    requirements = _fetch_requirements(proj_id)
    assert len(requirements) == 1
    assert requirements[0][1] == "FR-001"
    assert requirements[0][2] == "Manual FR-001"
    assert requirements[0][4] == "HUMAN_CREATED"
    gens = _fetch_generations(proj_id)
    assert len(gens) == 1
    assert gens[0][1] == "FAILED"
    assert gens[0][2] == "ValueError"


def test_rt25_concurrent_refinement_aborts_stale_regeneration(client: TestClient):
    headers, proj_id, owner_id = setup_project(client, "RT25R", "owner-rt25r@example.com")
    run_single(proj_id, owner_id, base_result())
    req = list_requirements(client, proj_id, headers)[0]

    async def refine_during():
        async with async_session_maker() as session:
            await requirement_service.update_requirement(session, uuid.UUID(proj_id), uuid.UUID(req["id"]), RequirementUpdate(title="Human refined title"))

    changed = base_result(reqs=[{"requirement_code": "FR-001", "title": "AI overwrite", "description": "AI overwrite", "requirement_type": "FUNCTIONAL", "priority": "LOW"}])
    outcome = asyncio.run(_run_gated_single(uuid.UUID(proj_id), uuid.UUID(owner_id), changed, refine_during))

    assert isinstance(outcome, ValueError)
    requirements = _fetch_requirements(proj_id)
    assert len(requirements) == 1
    assert requirements[0][0] == req["id"]
    assert requirements[0][2] == "Human refined title"
    assert requirements[0][3] == "DRAFT"
    assert requirements[0][4] == "AI_REFINED"
    assert any(gen[1] == "FAILED" and gen[2] == "ValueError" for gen in _fetch_generations(proj_id))


def test_rt25_concurrent_rejection_aborts_stale_regeneration(client: TestClient):
    headers, proj_id, owner_id = setup_project(client, "RT25", "owner-rt25@example.com")
    run_single(proj_id, owner_id, base_result())
    req = list_requirements(client, proj_id, headers)[0]

    async def reject_during():
        async with async_session_maker() as session:
            await requirement_service.reject_requirement(session, uuid.UUID(proj_id), uuid.UUID(req["id"]))

    changed = base_result(reqs=[{"requirement_code": "FR-001", "title": "AI overwrite", "description": "AI overwrite", "requirement_type": "FUNCTIONAL", "priority": "LOW"}])
    outcome = asyncio.run(_run_gated_single(uuid.UUID(proj_id), uuid.UUID(owner_id), changed, reject_during))

    assert isinstance(outcome, ValueError)
    requirements = _fetch_requirements(proj_id)
    assert len(requirements) == 1
    assert requirements[0][3] == "REJECTED"
    assert requirements[0][2] == "Submit SOS"
    assert any(gen[1] == "FAILED" and gen[2] == "ValueError" for gen in _fetch_generations(proj_id))


def test_rt26_persistence_failure_rolls_back_all_artifacts(client: TestClient):
    headers, proj_id, owner_id = setup_project(client, "RT26", "owner-rt26@example.com")
    seed = base_result(
        reqs=[
            {"requirement_code": "FR-001", "title": "Submit SOS", "description": "Citizen submits SOS", "requirement_type": "FUNCTIONAL", "priority": "HIGH"},
            {"requirement_code": "FR-002", "title": "Track help", "description": "Citizen tracks help", "requirement_type": "FUNCTIONAL", "priority": "MEDIUM"},
        ],
        use_cases=[{"use_case_code": "UC-001", "title": "Report", "description": "Report incident", "priority": "HIGH", "actor_name": "Citizen", "related_requirement_codes": ["FR-001"]}],
        stories=[{"story_code": "US-001", "title": "SOS", "story": "As a citizen I want to submit SOS so that help arrives", "priority": "HIGH", "related_requirement_code": "FR-001", "acceptance_criteria": ["Can submit"]}],
    )
    run_single(proj_id, owner_id, seed)
    before = _fetch_full_state(proj_id)

    second = base_result(
        reqs=[
            {"requirement_code": "FR-001", "title": "Submit SOS", "description": "Citizen submits SOS", "requirement_type": "FUNCTIONAL", "priority": "HIGH"},
            {"requirement_code": "FR-002", "title": "Track help now", "description": "Citizen tracks help live", "requirement_type": "FUNCTIONAL", "priority": "HIGH"},
        ],
        actors=[
            {"name": "Citizen", "description": "Reports incidents", "actor_type": "HUMAN"},
            {"name": "Volunteer", "description": "Responds to incidents", "actor_type": "HUMAN"},
        ],
        use_cases=[
            {"use_case_code": "UC-001", "title": "Report", "description": "Report incident", "priority": "HIGH", "actor_name": "Citizen", "related_requirement_codes": ["FR-001"]},
            {"use_case_code": "UC-002", "title": "Track", "description": "Track help", "priority": "MEDIUM", "actor_name": "Volunteer", "related_requirement_codes": ["FR-002"]},
        ],
        stories=[
            {"story_code": "US-001", "title": "SOS", "story": "As a citizen I want to submit SOS so that help arrives", "priority": "HIGH", "related_requirement_code": "FR-001", "acceptance_criteria": ["Can submit"]},
            {"story_code": "US-002", "title": "Track", "story": "As a citizen I want to track help so that I know status", "priority": "MEDIUM", "related_requirement_code": "FR-002", "acceptance_criteria": ["Can track"]},
            {"story_code": "US-003", "title": "Notify", "story": "As a citizen I want notifications so that I stay informed", "priority": "MEDIUM", "related_requirement_code": "FR-002", "acceptance_criteria": ["Can notify"]},
        ],
    )

    async def _run():
        from app.services import requirement as req_mod
        original_add = requirement_repository.add_acceptance_criterion
        calls = {"n": 0}

        async def failing_add(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] >= 2:
                raise RuntimeError("injected acceptance criterion failure")
            return await original_add(*args, **kwargs)

        requirement_repository.add_acceptance_criterion = failing_add
        old_get = req_mod.get_llm_provider
        old_agent = req_mod.RequirementAnalystAgent
        req_mod.get_llm_provider = lambda: object()
        req_mod.RequirementAnalystAgent = lambda provider: FakeAgent(second)
        try:
            async with async_session_maker() as session:
                with pytest.raises(RuntimeError) as excinfo:
                    await requirement_service.analyze_requirements(session, uuid.UUID(proj_id), "inject criterion failure", uuid.UUID(owner_id))
                return str(excinfo.value)
        finally:
            req_mod.get_llm_provider = old_get
            req_mod.RequirementAnalystAgent = old_agent
            requirement_repository.add_acceptance_criterion = original_add

    message = asyncio.run(_run())

    assert message == "injected acceptance criterion failure"
    assert _fetch_full_state(proj_id) == before
    gens = _fetch_generations(proj_id)
    assert len(gens) == 2
    assert gens[0][1] == "GENERATED"
    assert gens[1][1] == "FAILED"
    assert gens[1][2] == "RuntimeError"


def test_supplemental_secondary_audit_failure_does_not_mask_original(client: TestClient):
    headers, proj_id, owner_id = setup_project(client, "RTSEC", "owner-rtsec@example.com")

    async def _run():
        from app.services import requirement as req_mod
        original_update = requirement_repository.update_generation

        async def failing_update(*args, **kwargs):
            if kwargs.get("status") in ("GENERATED", "FAILED"):
                raise RuntimeError("injected persistence failure")
            return await original_update(*args, **kwargs)

        requirement_repository.update_generation = failing_update
        old_get = req_mod.get_llm_provider
        old_agent = req_mod.RequirementAnalystAgent
        req_mod.get_llm_provider = lambda: object()
        req_mod.RequirementAnalystAgent = lambda provider: FakeAgent(base_result())
        try:
            async with async_session_maker() as session:
                with pytest.raises(RuntimeError) as excinfo:
                    await requirement_service.analyze_requirements(session, uuid.UUID(proj_id), "inject double failure", uuid.UUID(owner_id))
                return str(excinfo.value)
        finally:
            req_mod.get_llm_provider = old_get
            req_mod.RequirementAnalystAgent = old_agent
            requirement_repository.update_generation = original_update

    message = asyncio.run(_run())

    assert message == "injected persistence failure"
    assert _fetch_counts(proj_id) == (0, 0, 0, 0)
    gens = _fetch_generations(proj_id)
    assert len(gens) == 1
    assert gens[0][1] == "RUNNING"


def test_competing_identical_regenerations_are_idempotent(client: TestClient):
    headers, proj_id, owner_id = setup_project(client, "RTID", "owner-rtid@example.com")
    run_single(proj_id, owner_id, base_result())
    before = _fetch_requirements(proj_id)
    before_counts = _fetch_counts(proj_id)

    outcome_one, outcome_two = asyncio.run(_run_gated_pair(uuid.UUID(proj_id), uuid.UUID(owner_id), [gated(base_result(), 0), gated(base_result(), 1)]))

    assert outcome_one["status"] == "GENERATED"
    assert outcome_two["status"] == "GENERATED"
    assert _fetch_requirements(proj_id) == before
    assert _fetch_counts(proj_id) == before_counts
    assert all(gen[1] == "GENERATED" for gen in _fetch_generations(proj_id))


def test_repository_refresh_sees_external_commit(client: TestClient):
    headers, proj_id, owner_id = setup_project(client, "RTREF", "owner-rtref@example.com")
    run_single(proj_id, owner_id, base_result())
    req = list_requirements(client, proj_id, headers)[0]

    async def _run():
        async with async_session_maker() as reader, async_session_maker() as writer:
            first = await requirement_repository.list_for_project(reader, uuid.UUID(proj_id))
            assert first[0].title == "Submit SOS"

            target = (await writer.execute(select(Requirement).where(Requirement.id == uuid.UUID(req["id"])))).scalar_one()
            target.title = "Externally updated"
            await writer.commit()

            stale = await requirement_repository.list_for_project(reader, uuid.UUID(proj_id))
            refreshed = await requirement_repository.list_for_project(reader, uuid.UUID(proj_id), refresh=True)
            return stale[0].title, refreshed[0].title

    stale_title, refreshed_title = asyncio.run(_run())
    assert stale_title == "Submit SOS"
    assert refreshed_title == "Externally updated"


def test_use_case_metadata_conflict_blocks_new_relationships(client: TestClient):
    headers, proj_id, owner_id = setup_project(client, "RTUC", "owner-rtuc@example.com")

    requirements = [
        {"requirement_code": "FR-001", "title": "Submit SOS", "description": "Citizen submits SOS", "requirement_type": "FUNCTIONAL", "priority": "HIGH"},
        {"requirement_code": "FR-002", "title": "Track help", "description": "Citizen tracks help", "requirement_type": "FUNCTIONAL", "priority": "MEDIUM"},
    ]
    first = base_result(reqs=requirements, use_cases=[{"use_case_code": "UC-001", "title": "Report", "description": "Report incident", "priority": "HIGH", "actor_name": "Citizen", "related_requirement_codes": ["FR-001"]}])
    run_single(proj_id, owner_id, first)

    second = base_result(reqs=requirements, use_cases=[{"use_case_code": "UC-001", "title": "Changed use case", "description": "Report incident", "priority": "HIGH", "actor_name": "Citizen", "related_requirement_codes": ["FR-001", "FR-002"]}])
    result = run_single(proj_id, owner_id, second)

    assert _fetch_use_case_title(proj_id, "UC-001") == "Report"
    assert _fetch_use_case_links(proj_id) == [("UC-001", "FR-001")]
    assert any(c["reason"] == "use_case_metadata_conflict_blocks_relationship" for c in result["reconciliation_summary"]["conflicts"])


def test_new_user_story_does_not_link_conflicting_requirement(client: TestClient):
    headers, proj_id, owner_id = setup_project(client, "RTUS", "owner-rtus@example.com")
    run_single(proj_id, owner_id, base_result())
    req = list_requirements(client, proj_id, headers)[0]
    client.post(f"/api/v1/projects/{proj_id}/requirements/{req['id']}/approve", headers=headers)

    result_data = base_result(reqs=[{"requirement_code": "FR-001", "title": "AI overwrite", "description": "AI overwrite", "requirement_type": "FUNCTIONAL", "priority": "LOW"}])
    result_data["use_cases"] = []
    result_data["user_stories"] = [{"story_code": "US-002", "title": "Track", "story": "As a citizen I want to track help so that I know status", "priority": "MEDIUM", "related_requirement_code": "FR-001", "acceptance_criteria": ["Can track"]}]
    result = run_single(proj_id, owner_id, result_data)

    stories = dict(_fetch_story_links(proj_id))
    assert stories["US-002"] is None
    assert any(c["artifact_type"] == "user_story" and "conflicting_requirement:FR-001" in c["reason"] for c in result["reconciliation_summary"]["conflicts"])


def test_historical_generation_payload_without_reconciliation_summary(client: TestClient):
    headers, proj_id, owner_id = setup_project(client, "RTHIST", "owner-rthist@example.com")

    async def _insert():
        async with async_session_maker() as session:
            generation = RequirementGeneration(
                project_id=uuid.UUID(proj_id),
                agent_type="RequirementAnalystAgent",
                agent_version="legacy-v1",
                prompt_version="legacy-p1",
                input_payload={"user_request": "legacy request"},
                output_payload={"functional_requirements": [{"requirement_code": "FR-001", "title": "Legacy"}]},
                model_provider="mock",
                model_name="mock",
                status="GENERATED",
                created_by=uuid.UUID(owner_id),
            )
            session.add(generation)
            await session.commit()
            await session.refresh(generation)
            return str(generation.id)

    generation_id = asyncio.run(_insert())
    resp = client.get(f"/api/v1/projects/{proj_id}/requirements/generations/{generation_id}", headers=headers)
    assert resp.status_code == status.HTTP_200_OK
    body = resp.json()
    assert "reconciliation_summary" not in (body["output_payload"] or {})
