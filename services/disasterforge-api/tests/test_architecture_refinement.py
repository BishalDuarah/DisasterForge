"""
Phase 3.x - POST /api/v1/projects/{project_id}/architectures/refine

Covers: basic refinement, versioning, provenance/lineage, rejection cases,
immutability hardening, failure semantics, traceability, agent prompt
contract, and MockProvider determinism. Uses MockProvider. No real LLM calls.
"""
import asyncio
import uuid

from fastapi import status, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.db.session import async_session_maker
from app.models.architecture import Architecture, ArchitectureComponent
from app.models.requirement import Requirement
from app.services.architecture import ArchitectureService
from ai_engine.agents.agents import ArchitectureAnalystAgent, ArchitectureAnalystInput
from ai_engine.providers.mock import MockProvider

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
        "/api/v1/organizations", json={"name": "Org"}, headers=owner_headers
    ).json()
    proj = client.post(
        "/api/v1/projects",
        json={
            "name": "RefineProject",
            "description": "Refinement test project",
            "disaster_type": "flood",
            "organization_id": org["id"],
        },
        headers=owner_headers,
    ).json()
    return org["id"], proj["id"]


def _make_project(client: TestClient, email: str):
    create_user(client, f"Owner {email}", email)
    headers = get_headers(login_user(client, email))
    org, proj = create_org_and_proj(client, headers)
    return headers, proj


def _approve_req(client: TestClient, headers, proj_id, code="FR-001"):
    resp = client.post(
        f"/api/v1/projects/{proj_id}/requirements",
        json={
            "requirement_code": code,
            "title": f"{code} title",
            "description": f"{code} description",
            "requirement_type": "FUNCTIONAL",
            "priority": "HIGH",
        },
        headers=headers,
    )
    assert resp.status_code == status.HTTP_201_CREATED, resp.text
    req = resp.json()
    appr = client.post(
        f"/api/v1/projects/{proj_id}/requirements/{req['id']}/approve", headers=headers
    )
    assert appr.status_code == status.HTTP_200_OK, appr.text
    return req


def _generate_v1(client: TestClient, headers, proj_id, request="Propose v1 setup"):
    res = client.post(
        f"/api/v1/projects/{proj_id}/architectures/analyze",
        json={"user_request": request},
        headers=headers,
    )
    assert res.status_code == status.HTTP_200_OK, res.text
    return res.json()


def _artifact_requirement_codes(arch):
    codes = set()
    for bucket in "components", "data_entities", "apis", "decisions":
        for art in arch[bucket]:
            for r in art["requirements"]:
                codes.add(r["requirement_code"])
    return codes


def _arch_input(provider: MockProvider, *, source=None, instruction=None,
                approved=None, user_request=""):
    approved = approved or [
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "FR-001",
            "title": "Title",
            "description": "Description",
            "requirement_type": "FUNCTIONAL",
            "priority": "HIGH",
        }
    ]
    return ArchitectureAnalystInput(
        project_name="FloodShield",
        project_description="Flood management system",
        disaster_type="flood",
        approved_requirements=approved,
        actors=[],
        use_cases=[],
        user_stories=[],
        user_request=user_request,
        source_architecture=source,
        refinement_instruction=instruction,
    )


def _source_snapshot():
    return {
        "architecture_id": str(uuid.uuid4()),
        "version": 1,
        "title": "Architecture Draft v1",
        "description": "Seeded base architecture for refinement.",
        "architecture_style": "MODULAR_MONOLITH",
        "status": "DRAFT",
        "source": "AI_GENERATED",
        "components": [
            {
                "component_code": "CMP-001",
                "name": "Citizen Portal",
                "component_type": "FRONTEND",
                "description": "Portal for SOS submission.",
                "responsibilities": ["Citizen auth", "SOS submission"],
                "technology": "React + TS",
                "source": "AI_GENERATED",
            }
        ],
        "component_relationships": [],
        "data_entities": [],
        "apis": [],
        "architecture_decisions": [],
        "requirement_mappings": [
            {"artifact_code": "CMP-001", "requirement_code": "FR-001"}
        ],
    }


async def _seed_base(project_id, user_id):
    """Seed a DRAFT base architecture directly (no generation rows)."""
    async with async_session_maker() as session:
        req_res = await session.execute(
            select(Requirement).where(
                Requirement.project_id == project_id,
                Requirement.requirement_code == "FR-001",
            )
        )
        req = req_res.scalars().first()
        arch = Architecture(
            id=uuid.uuid4(),
            project_id=project_id,
            version=1,
            title="Architecture Draft v1",
            description="Seeded base architecture for refinement.",
            architecture_style="MODULAR_MONOLITH",
            status="DRAFT",
            source="HUMAN_CREATED",
            created_by=user_id,
        )
        session.add(arch)
        await session.flush()
        comp = ArchitectureComponent(
            id=uuid.uuid4(),
            architecture_id=arch.id,
            component_code="CMP-001",
            name="Citizen Portal",
            component_type="FRONTEND",
            description="Portal for SOS submission.",
            responsibilities=["Citizen auth", "SOS submission"],
            technology="React + TS",
            source="HUMAN_CREATED",
            requirements=[req],
        )
        session.add(comp)
        await session.commit()
        return str(arch.id)


# =====================================================================
# A. BASIC REFINEMENT FLOW
# =====================================================================

def test_refine_basic_success(client: TestClient):
    headers, proj = _make_project(client, "refbasic@example.com")
    _approve_req(client, headers, proj)

    gen1 = _generate_v1(client, headers, proj)
    v1_id = gen1["architecture_id"]
    v1_before = client.get(f"/api/v1/projects/{proj}/architectures/{v1_id}", headers=headers).json()
    assert v1_before["version"] == 1
    assert v1_before["status"] == "DRAFT"
    assert v1_before["source"] == "AI_GENERATED"

    res = client.post(
        f"/api/v1/projects/{proj}/architectures/refine",
        json={"base_architecture_id": v1_id, "refinement_instruction": "Add caching layer"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["status"] == "GENERATED"
    assert body["version"] == 2
    assert body["architecture_status"] == "DRAFT"
    assert body["source"] == "AI_REFINED"
    assert body["coverage_percentage"] == 100.0
    assert body["result"]["architecture_summary"]
    assert body["generation_id"]

    v2 = client.get(
        f"/api/v1/projects/{proj}/architectures/{body['architecture_id']}",
        headers=headers,
    ).json()
    assert v2["version"] == 2
    assert v2["status"] == "DRAFT"
    assert v2["source"] == "AI_REFINED"
    assert [c["component_code"] for c in v2["components"]] == [
        c["component_code"] for c in v1_before["components"]
    ]
    assert len(v2["data_entities"]) == len(v1_before["data_entities"])
    assert len(v2["apis"]) == len(v1_before["apis"])
    assert len(v2["decisions"]) == len(v1_before["decisions"])

    v1_after = client.get(f"/api/v1/projects/{proj}/architectures/{v1_id}", headers=headers).json()
    assert v1_after["version"] == 1
    assert v1_after["status"] == "DRAFT"
    assert v1_after["source"] == "AI_GENERATED"
    assert [c["component_code"] for c in v1_after["components"]] == [
        c["component_code"] for c in v1_before["components"]
    ]
    assert v1_after["description"] == v1_before["description"]

    history = client.get(f"/api/v1/projects/{proj}/architectures/generations", headers=headers).json()
    assert len(history) == 2
    refine_gen = next(
        g for g in history
        if g["status"] == "GENERATED" and g["architecture_id"] == body["architecture_id"]
    )
    inp = refine_gen["input_payload"]
    assert inp["operation"] == "REFINE"
    assert inp["base_architecture_id"] == v1_id
    assert inp["refinement_instruction"] == "Add caching layer"
    assert inp["source_architecture_snapshot"]["version"] == 1
    assert inp["parent_generation_id"] == gen1["generation_id"]


# =====================================================================
# B. VERSIONING (max+1, no duplicates)
# =====================================================================

def test_refine_versioning_increments(client: TestClient):
    headers, proj = _make_project(client, "refver@example.com")
    _approve_req(client, headers, proj)

    cur_id = _generate_v1(client, headers, proj)["architecture_id"]
    expected_next = 2
    for step in range(2):
        res = client.post(
            f"/api/v1/projects/{proj}/architectures/refine",
            json={
                "base_architecture_id": cur_id,
                "refinement_instruction": f"Refinement step {step + 1}",
            },
            headers=headers,
        )
        assert res.status_code == status.HTTP_200_OK
        body = res.json()
        assert body["version"] == expected_next
        cur_id = body["architecture_id"]
        expected_next += 1

    archs = client.get(f"/api/v1/projects/{proj}/architectures", headers=headers).json()
    versions = [a["version"] for a in archs]
    assert versions == [3, 2, 1]
    assert len(versions) == len(set(versions))
    base_arch = next(a for a in archs if a["version"] == 1)
    assert base_arch["status"] == "DRAFT"
    assert base_arch["source"] == "AI_GENERATED"


# =====================================================================
# C. PROVENANCE / LINEAGE
# =====================================================================

def test_refine_lineage_and_generation_lifecycle(client: TestClient):
    headers, proj = _make_project(client, "refgen@example.com")
    _approve_req(client, headers, proj)
    user_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
    base_id = asyncio.run(_seed_base(uuid.UUID(proj), uuid.UUID(user_id)))

    res = client.post(
        f"/api/v1/projects/{proj}/architectures/refine",
        json={"base_architecture_id": base_id, "refinement_instruction": "Add caching layer"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["version"] == 2
    assert body["architecture_status"] == "DRAFT"
    assert body["coverage_percentage"] == 100.0

    gen = client.get(
        f"/api/v1/projects/{proj}/architectures/generations/{body['generation_id']}",
        headers=headers,
    ).json()
    assert gen["status"] == "GENERATED"
    assert gen["architecture_id"] == body["architecture_id"]
    assert gen["agent_type"] == "Architecture Analyst Agent"
    inp = gen["input_payload"]
    assert inp["operation"] == "REFINE"
    assert inp["base_architecture_id"] == base_id
    assert "parent_generation_id" not in inp
    assert inp["source_architecture_snapshot"]["status"] == "DRAFT"
    assert inp["source_architecture_snapshot"]["components"][0]["component_code"] == "CMP-001"

    base_after = client.get(f"/api/v1/projects/{proj}/architectures/{base_id}", headers=headers).json()
    assert base_after["version"] == 1
    assert base_after["status"] == "DRAFT"
    assert base_after["source"] == "HUMAN_CREATED"


# =====================================================================
# D. REJECTION CASES (authn/authz, missing/foreign base, lifecycle, validation)
# =====================================================================

def test_refine_rejection_cases(client: TestClient):
    headers_owner, proj_a = _make_project(client, "refreject@example.com")
    _approve_req(client, headers_owner, proj_a)

    v1 = _generate_v1(client, headers_owner, proj_a)
    v1_id = v1["architecture_id"]

    # Stranger (non-member) -> 403
    create_user(client, "Stranger", "stranger_ref@example.com")
    headers_stranger = get_headers(login_user(client, "stranger_ref@example.com"))
    res = client.post(
        f"/api/v1/projects/{proj_a}/architectures/refine",
        json={"base_architecture_id": v1_id, "refinement_instruction": "x"},
        headers=headers_stranger,
    )
    assert res.status_code == status.HTTP_403_FORBIDDEN

    # Missing/random base -> 404
    res = client.post(
        f"/api/v1/projects/{proj_a}/architectures/refine",
        json={"base_architecture_id": str(uuid.uuid4()), "refinement_instruction": "x"},
        headers=headers_owner,
    )
    assert res.status_code == status.HTTP_404_NOT_FOUND

    # Foreign base (from another project) -> 404
    other_org = client.post(
        "/api/v1/organizations", json={"name": "OtherOrg"}, headers=headers_owner
    ).json()
    other = client.post(
        "/api/v1/projects",
        json={
            "name": "OtherProject",
            "description": "Other",
            "disaster_type": "earthquake",
            "organization_id": other_org["id"],
        },
        headers=headers_owner,
    )
    assert other.status_code == status.HTTP_201_CREATED
    proj_b = other.json()["id"]
    _approve_req(client, headers_owner, proj_b, code="FR-001")
    foreign_v1 = _generate_v1(client, headers_owner, proj_b, request="Propose foreign")
    res = client.post(
        f"/api/v1/projects/{proj_a}/architectures/refine",
        json={
            "base_architecture_id": foreign_v1["architecture_id"],
            "refinement_instruction": "x",
        },
        headers=headers_owner,
    )
    assert res.status_code == status.HTTP_404_NOT_FOUND

    # APPROVED base -> 409
    client.post(f"/api/v1/projects/{proj_a}/architectures/{v1_id}/approve", headers=headers_owner)
    res = client.post(
        f"/api/v1/projects/{proj_a}/architectures/refine",
        json={"base_architecture_id": v1_id, "refinement_instruction": "x"},
        headers=headers_owner,
    )
    assert res.status_code == status.HTTP_409_CONFLICT

    # REJECTED base -> 409
    v2 = _generate_v1(client, headers_owner, proj_a, request="Propose v2")
    client.post(f"/api/v1/projects/{proj_a}/architectures/{v2['architecture_id']}/reject", headers=headers_owner)
    res = client.post(
        f"/api/v1/projects/{proj_a}/architectures/refine",
        json={"base_architecture_id": v2["architecture_id"], "refinement_instruction": "x"},
        headers=headers_owner,
    )
    assert res.status_code == status.HTTP_409_CONFLICT

    # Validation: missing base -> 422
    res = client.post(
        f"/api/v1/projects/{proj_a}/architectures/refine",
        json={"refinement_instruction": "x"},
        headers=headers_owner,
    )
    assert res.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    # Validation: whitespace-only instruction -> 422
    res = client.post(
        f"/api/v1/projects/{proj_a}/architectures/refine",
        json={"base_architecture_id": str(uuid.uuid4()), "refinement_instruction": "   "},
        headers=headers_owner,
    )
    assert res.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    # Validation: instruction too long -> 422
    res = client.post(
        f"/api/v1/projects/{proj_a}/architectures/refine",
        json={"base_architecture_id": str(uuid.uuid4()), "refinement_instruction": "x" * 2001},
        headers=headers_owner,
    )
    assert res.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    # Validation: unexpected/forbidden body fields rejected -> 422
    res = client.post(
        f"/api/v1/projects/{proj_a}/architectures/refine",
        json={
            "base_architecture_id": str(uuid.uuid4()),
            "refinement_instruction": "x",
            "project_id": proj_a,
            "version": 99,
            "status": "APPROVED",
        },
        headers=headers_owner,
    )
    assert res.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


# =====================================================================
# E. IMMUTABILITY HARDENING
# =====================================================================

def test_refine_immutability(client: TestClient):
    headers, proj = _make_project(client, "refimmut@example.com")
    _approve_req(client, headers, proj)

    v1 = _generate_v1(client, headers, proj)
    v1_id = v1["architecture_id"]
    arch1 = client.get(f"/api/v1/projects/{proj}/architectures/{v1_id}", headers=headers).json()
    comp_id = arch1["components"][0]["id"]

    # DRAFT component modification still works, provenance flips to AI_REFINED
    res = client.patch(
        f"/api/v1/projects/{proj}/architectures/{v1_id}/components/{comp_id}",
        json={"name": "Portal v1.1"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["source"] == "AI_REFINED"

    # Approve v1, then double-approve -> 409
    client.post(f"/api/v1/projects/{proj}/architectures/{v1_id}/approve", headers=headers)
    res = client.post(f"/api/v1/projects/{proj}/architectures/{v1_id}/approve", headers=headers)
    assert res.status_code == status.HTTP_409_CONFLICT

    # APPROVED component modification -> 409
    res = client.patch(
        f"/api/v1/projects/{proj}/architectures/{v1_id}/components/{comp_id}",
        json={"name": "Portal v9"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_409_CONFLICT

    # APPROVED architecture cannot be refined
    res = client.post(
        f"/api/v1/projects/{proj}/architectures/refine",
        json={"base_architecture_id": v1_id, "refinement_instruction": "x"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_409_CONFLICT

    # Generate v2 and reject it.
    v2 = _generate_v1(client, headers, proj, request="Propose v2")
    v2_id = v2["architecture_id"]
    client.post(f"/api/v1/projects/{proj}/architectures/{v2_id}/reject", headers=headers)
    arch2 = client.get(f"/api/v1/projects/{proj}/architectures/{v2_id}", headers=headers).json()
    comp2_id = arch2["components"][0]["id"]

    # REJECTED component modification -> 409
    res = client.patch(
        f"/api/v1/projects/{proj}/architectures/{v2_id}/components/{comp2_id}",
        json={"name": "Nope"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_409_CONFLICT

    # REJECTED re-approve -> 409
    res = client.post(f"/api/v1/projects/{proj}/architectures/{v2_id}/approve", headers=headers)
    assert res.status_code == status.HTTP_409_CONFLICT

    # REJECTED re-reject -> 409
    res = client.post(f"/api/v1/projects/{proj}/architectures/{v2_id}/reject", headers=headers)
    assert res.status_code == status.HTTP_409_CONFLICT

    # REJECTED architecture cannot be refined
    res = client.post(
        f"/api/v1/projects/{proj}/architectures/refine",
        json={"base_architecture_id": v2_id, "refinement_instruction": "x"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_409_CONFLICT


# =====================================================================
# F. FAILURE SEMANTICS
# =====================================================================

def test_refine_failure_semantics(client: TestClient):
    headers, proj = _make_project(client, "reffail@example.com")
    _approve_req(client, headers, proj)

    v1 = _generate_v1(client, headers, proj)
    v1_id = v1["architecture_id"]

    res = client.post(
        f"/api/v1/projects/{proj}/architectures/refine",
        json={"base_architecture_id": v1_id, "refinement_instruction": "Trigger failure payload"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_502_BAD_GATEWAY

    history = client.get(f"/api/v1/projects/{proj}/architectures/generations", headers=headers).json()
    assert len(history) == 2
    failed_run = next(g for g in history if g["status"] == "FAILED")
    assert failed_run["error_code"] == "LLMProviderError"
    assert "Simulated LLM provider failure" in failed_run["error_message"]
    assert failed_run["architecture_id"] is None

    archs = client.get(f"/api/v1/projects/{proj}/architectures", headers=headers).json()
    assert len(archs) == 1
    assert archs[0]["version"] == 1
    assert archs[0]["status"] == "DRAFT"


# =====================================================================
# G. TRACEABILITY
# =====================================================================

def test_refine_traceability(client: TestClient):
    headers, proj = _make_project(client, "reftrace@example.com")
    _approve_req(client, headers, proj, "FR-001")
    _approve_req(client, headers, proj, "FR-002")

    v1 = _generate_v1(client, headers, proj)
    v1_id = v1["architecture_id"]
    cov1 = client.get(
        f"/api/v1/projects/{proj}/architectures/{v1_id}/coverage", headers=headers
    ).json()["coverage_percentage"]
    # Mock architecture generation maps only FR-001 -> 50% of the two approved reqs
    assert cov1 == 50.0

    res = client.post(
        f"/api/v1/projects/{proj}/architectures/refine",
        json={"base_architecture_id": v1_id, "refinement_instruction": "Add caching layer"},
        headers=headers,
    )
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["coverage_percentage"] == 50.0

    v2 = client.get(
        f"/api/v1/projects/{proj}/architectures/{body['architecture_id']}",
        headers=headers,
    ).json()
    mapped_codes = _artifact_requirement_codes(v2)
    assert mapped_codes == {"FR-001"}

    # Valid mappings are preserved: refined architecture retains FR-001 mapping counts
    assert sum(
        1 for m in body["result"]["requirement_mappings"] if m["requirement_code"] == "FR-001"
    ) > 0


def test_refine_rejects_fabricated_requirement_mapping(client: TestClient):
    headers, proj = _make_project(client, "reffab@example.com")
    _approve_req(client, headers, proj)
    user_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
    project_uuid = uuid.UUID(proj)

    async def _run():
        async with async_session_maker() as session:
            service = ArchitectureService()
            reqs = await service.req_repo.list_for_project(
                session, project_uuid, status_filter="APPROVED"
            )
            gen = await service.repo.create_generation(
                db=session,
                project_id=project_uuid,
                agent_type="ArchitectureAnalystAgent",
                agent_version="v",
                prompt_version="1.0",
                input_payload={"operation": "REFINE"},
                approved_requirement_snapshot=[],
                model_provider="mock",
                model_name="mock-model",
                created_by=uuid.UUID(user_id),
            )
            await session.commit()
            result_dict = {
                "architecture_style": "MODULAR_MONOLITH",
                "architecture_summary": "Fabricated mapping.",
                "components": [
                    {
                        "component_code": "CMP-001",
                        "name": "Fake Component",
                        "component_type": "SERVICE",
                        "description": "desc",
                        "responsibilities": ["r"],
                        "technology": "t",
                    }
                ],
                "component_relationships": [],
                "data_entities": [],
                "apis": [],
                "architecture_decisions": [],
                "requirement_mappings": [
                    {"artifact_code": "CMP-001", "requirement_code": "FR-999"}
                ],
                "assumptions": [],
                "risks": [],
                "ambiguities": [],
            }
            try:
                await service._persist_architecture_success(
                    db=session,
                    project_id=project_uuid,
                    gen_id=gen.id,
                    result_dict=result_dict,
                    latency_ms=1,
                    metadata={},
                    approved_reqs=reqs,
                    created_by=uuid.UUID(user_id),
                )
            except HTTPException as exc:
                return exc.status_code, exc.detail
            return None, None

    status_code, detail = asyncio.run(_run())
    assert status_code == 400
    assert "FR-999" in detail


# =====================================================================
# H. AGENT PROMPT CONTRACT
# =====================================================================

def test_refine_agent_prompt_contract():
    provider = MockProvider()
    agent = ArchitectureAnalystAgent(provider)
    source = _source_snapshot()
    asyncio.run(agent.execute(_arch_input(provider, source=source, instruction="Add caching layer")))

    assert "Refinement Mode Rules" in provider.last_system_instruction
    assert "Existing Source Architecture (refinement base):" in provider.last_user_prompt
    assert "Refinement Instruction:" in provider.last_user_prompt
    assert "Approved Source Requirements:" in provider.last_user_prompt

    provider2 = MockProvider()
    agent2 = ArchitectureAnalystAgent(provider2)
    asyncio.run(agent2.execute(_arch_input(provider2, user_request="Plain generation")))

    assert "Refinement Mode Rules" not in provider2.last_system_instruction
    assert "Refinement Instruction:" not in provider2.last_user_prompt
    assert "Existing Source Architecture" not in provider2.last_user_prompt


# =====================================================================
# I. MOCK PROVIDER DETERMINISM
# =====================================================================

def test_mock_provider_refinement_deterministic():
    source = _source_snapshot()
    instruction = "Add a caching layer"

    def run():
        provider = MockProvider()
        result = asyncio.run(
            ArchitectureAnalystAgent(provider).execute(
                _arch_input(provider, source=source, instruction=instruction)
            )
        )
        return result.model_dump()

    first = run()
    second = run()
    assert first == second
    assert "Refined per instruction: Add a caching layer" in first["architecture_summary"]

    def stripped(comps):
        return [{k: v for k, v in c.items() if k != "source"} for c in comps]

    assert stripped(first["components"]) == stripped(source["components"])
    assert first["architecture_style"] == source["architecture_style"]
    assert first["requirement_mappings"] == source["requirement_mappings"]

    provider3 = MockProvider()
    plain = asyncio.run(
        ArchitectureAnalystAgent(provider3).execute(
            _arch_input(provider3, user_request="Plain generation")
        )
    ).model_dump()
    assert "Refined per instruction" not in plain["architecture_summary"]