import pytest
import uuid
from fastapi import status
from fastapi.testclient import TestClient
from app.core.config import settings
from app.repositories.requirement import requirement_repository
from app.services.requirement import requirement_service

# Enforce mock LLM provider for tests
settings.LLM_PROVIDER = "mock"

# Helper functions from test_sprint1
def create_user(client: TestClient, name: str, email: str, password: str = "password123"):
    response = client.post(
        "/api/v1/auth/register",
        json={"name": name, "email": email, "password": password}
    )
    assert response.status_code == status.HTTP_201_CREATED
    return response.json()

def login_user(client: TestClient, email: str, password: str = "password123"):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password}
    )
    assert response.status_code == status.HTTP_200_OK
    return response.json()

def get_headers(token_resp):
    return {"Authorization": f"Bearer {token_resp['access_token']}"}

def get_user_id(client: TestClient, email: str) -> str:
    token = login_user(client, email)
    me_resp = client.get("/api/v1/auth/me", headers=get_headers(token))
    return me_resp.json()["id"]

def create_org_and_proj(client: TestClient, owner_headers):
    org = client.post("/api/v1/organizations", json={"name": "Org"}, headers=owner_headers).json()
    proj = client.post(
        "/api/v1/projects",
        json={"name": "FloodShield", "description": "Flood App", "disaster_type": "flood", "organization_id": org["id"]},
        headers=owner_headers
    ).json()
    return org["id"], proj["id"]


# =====================================================================
# 1. ACCESS CONTROL TESTS
# =====================================================================

def test_requirements_access_control(client: TestClient):
    # Owner A
    create_user(client, "Owner A", "ownera@example.com")
    headers_a = get_headers(login_user(client, "ownera@example.com"))
    org_a, proj_a = create_org_and_proj(client, headers_a)

    # Stranger B
    create_user(client, "Stranger B", "strangerb@example.com")
    headers_b = get_headers(login_user(client, "strangerb@example.com"))

    # Stranger B attempts to list requirements (should fail)
    resp = client.get(f"/api/v1/projects/{proj_a}/requirements", headers=headers_b)
    assert resp.status_code == status.HTTP_403_FORBIDDEN

    # Stranger B attempts to manually create a requirement (should fail)
    resp = client.post(
        f"/api/v1/projects/{proj_a}/requirements",
        json={
            "requirement_code": "FR-001",
            "title": "SOS reporting",
            "description": "Report SOS incident",
            "requirement_type": "FUNCTIONAL",
            "priority": "CRITICAL"
        },
        headers=headers_b
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN

    # Stranger B attempts to trigger analysis (should fail)
    resp = client.post(
        f"/api/v1/projects/{proj_a}/requirements/analyze",
        json={"description": "Citizen SOS report flow"},
        headers=headers_b
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN

    # Stranger B attempts to list generations (should fail)
    resp = client.get(f"/api/v1/projects/{proj_a}/requirements/generations", headers=headers_b)
    assert resp.status_code == status.HTTP_403_FORBIDDEN


# =====================================================================
# 2. MANUAL REQUIREMENTS TESTS
# =====================================================================

def test_manual_requirement_crud_and_uniqueness(client: TestClient):
    create_user(client, "Owner", "owner@example.com")
    headers = get_headers(login_user(client, "owner@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    # Create Requirement
    create_resp = client.post(
        f"/api/v1/projects/{proj_id}/requirements",
        json={
            "requirement_code": "FR-001",
            "title": "Citizen SOS Submission",
            "description": "Allows citizens to request help with coordinates",
            "requirement_type": "FUNCTIONAL",
            "priority": "CRITICAL"
        },
        headers=headers
    )
    assert create_resp.status_code == status.HTTP_201_CREATED
    req = create_resp.json()
    assert req["requirement_code"] == "FR-001"
    assert req["source"] == "HUMAN_CREATED"
    assert req["status"] == "DRAFT"
    assert req["confidence"] is None
    req_id = req["id"]

    # Duplicate code check (should conflict)
    dup_resp = client.post(
        f"/api/v1/projects/{proj_id}/requirements",
        json={
            "requirement_code": "FR-001",
            "title": "Duplicate title",
            "description": "Same code is rejected",
            "requirement_type": "FUNCTIONAL",
            "priority": "LOW"
        },
        headers=headers
    )
    assert dup_resp.status_code == status.HTTP_409_CONFLICT

    # Get details
    get_resp = client.get(f"/api/v1/projects/{proj_id}/requirements/{req_id}", headers=headers)
    assert get_resp.status_code == status.HTTP_200_OK
    assert get_resp.json()["title"] == "Citizen SOS Submission"

    # List requirements
    list_resp = client.get(f"/api/v1/projects/{proj_id}/requirements", headers=headers)
    assert len(list_resp.json()) == 1


# =====================================================================
# 3. AI GENERATION TESTS
# =====================================================================

def test_ai_generation_and_failed_lifecycle(client: TestClient):
    create_user(client, "Owner", "owner@example.com")
    headers = get_headers(login_user(client, "owner@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    # Trigger AI generation using MockProvider
    gen_resp = client.post(
        f"/api/v1/projects/{proj_id}/requirements/analyze",
        json={"description": "Citizen reporting SOS and coordinators dispatching teams"},
        headers=headers
    )
    assert gen_resp.status_code == status.HTTP_200_OK
    gen = gen_resp.json()
    assert gen["status"] == "GENERATED"
    assert gen["model_provider"] == "mock"
    assert len(gen["analysis"]["actors"]) > 0
    assert len(gen["analysis"]["functional_requirements"]) > 0

    # Verify audit record is saved in history
    hist_resp = client.get(f"/api/v1/projects/{proj_id}/requirements/generations", headers=headers)
    assert hist_resp.status_code == status.HTTP_200_OK
    assert len(hist_resp.json()) == 1
    assert hist_resp.json()[0]["status"] == "GENERATED"

    # Verify project-level trace draft artifacts are persisted as DRAFT
    req_resp = client.get(f"/api/v1/projects/{proj_id}/requirements", headers=headers)
    assert len(req_resp.json()) > 0
    assert req_resp.json()[0]["source"] == "AI_GENERATED"
    assert req_resp.json()[0]["status"] == "DRAFT"

    # Test generation failure logic
    # The MockProvider raises LLMProviderError when description contains 'Trigger failure payload'
    fail_resp = client.post(
        f"/api/v1/projects/{proj_id}/requirements/analyze",
        json={"description": "Trigger failure payload"},
        headers=headers
    )
    assert fail_resp.status_code == status.HTTP_502_BAD_GATEWAY

    # Check history: the failed generation must still be saved in the database
    hist_resp = client.get(f"/api/v1/projects/{proj_id}/requirements/generations", headers=headers)
    # The history list should now contain 2 generations (one SUCCESS, one FAILED)
    generations = hist_resp.json()
    assert len(generations) == 2
    failed_record = next(g for g in generations if g["status"] == "FAILED")
    assert failed_record["error_code"] is not None
    assert failed_record["error_message"] is not None


# =====================================================================
# 4. HUMAN REFINEMENT TESTS
# =====================================================================

def test_human_refinement_provenance(client: TestClient):
    create_user(client, "Owner", "owner@example.com")
    headers = get_headers(login_user(client, "owner@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    # 1. Trigger AI Generation to populate draft requirements
    client.post(
        f"/api/v1/projects/{proj_id}/requirements/analyze",
        json={"description": "Citizen SOS submission"},
        headers=headers
    )

    # Fetch generated draft requirement
    reqs = client.get(f"/api/v1/projects/{proj_id}/requirements", headers=headers).json()
    req = reqs[0]
    assert req["source"] == "AI_GENERATED"
    req_id = req["id"]

    # 2. Material Update: changes source to AI_REFINED
    patch_resp = client.patch(
        f"/api/v1/projects/{proj_id}/requirements/{req_id}",
        json={"title": "Completely new refined title", "description": "Refined description content"},
        headers=headers
    )
    assert patch_resp.status_code == status.HTTP_200_OK
    assert patch_resp.json()["source"] == "AI_REFINED"

    # 3. Non-material Update (saving without change): leaves source unchanged
    patch_same = client.patch(
        f"/api/v1/projects/{proj_id}/requirements/{req_id}",
        json={"title": "Completely new refined title"},
        headers=headers
    )
    assert patch_same.status_code == status.HTTP_200_OK
    assert patch_same.json()["source"] == "AI_REFINED"

    # 4. Human manual refinement: HUMAN_CREATED -> HUMAN_REFINED
    manual_req = client.post(
        f"/api/v1/projects/{proj_id}/requirements",
        json={
            "requirement_code": "CON-999",
            "title": "Local manual limit",
            "description": "Description detail limit",
            "requirement_type": "CONSTRAINT",
            "priority": "LOW"
        },
        headers=headers
    ).json()
    assert manual_req["source"] == "HUMAN_CREATED"

    patch_manual = client.patch(
        f"/api/v1/projects/{proj_id}/requirements/{manual_req['id']}",
        json={"description": "Updated manual description details"},
        headers=headers
    )
    assert patch_manual.json()["source"] == "HUMAN_REFINED"


# =====================================================================
# 5. APPROVAL & REJECTION TESTS
# =====================================================================

def test_requirement_approvals_rbac(client: TestClient):
    create_user(client, "Owner", "owner@example.com")
    token_owner = login_user(client, "owner@example.com")
    headers_owner = get_headers(token_owner)
    org_id, proj_id = create_org_and_proj(client, headers_owner)

    # Register member and add as DEVELOPER
    create_user(client, "Dev User", "dev@example.com")
    dev_id = get_user_id(client, "dev@example.com")
    headers_dev = get_headers(login_user(client, "dev@example.com"))

    # Add Dev to Org
    client.post(
        f"/api/v1/organizations/{org_id}/members",
        json={"user_id": dev_id, "role": "MEMBER"},
        headers=headers_owner
    )
    # Add Dev to Project as DEVELOPER
    client.post(
        f"/api/v1/projects/{proj_id}/members",
        json={"user_id": dev_id, "role": "DEVELOPER"},
        headers=headers_owner
    )

    # Create manual draft requirement
    req = client.post(
        f"/api/v1/projects/{proj_id}/requirements",
        json={
            "requirement_code": "FR-100",
            "title": "Draft test",
            "description": "Require manual draft validation",
            "requirement_type": "FUNCTIONAL",
            "priority": "LOW"
        },
        headers=headers_owner
    ).json()
    req_id = req["id"]

    # Developer attempts to approve (should be rejected)
    dev_app = client.post(f"/api/v1/projects/{proj_id}/requirements/{req_id}/approve", headers=headers_dev)
    assert dev_app.status_code == status.HTTP_403_FORBIDDEN

    # Owner approves (should succeed)
    owner_app = client.post(f"/api/v1/projects/{proj_id}/requirements/{req_id}/approve", headers=headers_owner)
    assert owner_app.status_code == status.HTTP_200_OK
    assert owner_app.json()["status"] == "APPROVED"
    assert owner_app.json()["approved_by"] == get_user_id(client, "owner@example.com")
    assert owner_app.json()["approved_at"] is not None

    # Try to reject approved requirement (rejection of requirement)
    req_rejection = client.post(f"/api/v1/projects/{proj_id}/requirements/{req_id}/reject", headers=headers_owner)
    assert req_rejection.status_code == status.HTTP_200_OK
    assert req_rejection.json()["status"] == "REJECTED"


# =====================================================================
# 6. TRACEABILITY & MULTI-TENANT ISOLATION TESTS
# =====================================================================

def test_traceability_relationships(client: TestClient):
    create_user(client, "Owner", "owner@example.com")
    headers = get_headers(login_user(client, "owner@example.com"))
    _, proj_id = create_org_and_proj(client, headers)

    # Trigger AI generation to generate traceable artifacts
    client.post(
        f"/api/v1/projects/{proj_id}/requirements/analyze",
        json={"description": "Citizen SOS flow and coordinator mapping"},
        headers=headers
    )

    # 1. Verify Actors
    actors_resp = client.get(f"/api/v1/projects/{proj_id}/requirements-metadata/actors", headers=headers)
    assert len(actors_resp.json()) > 0

    # 2. Verify Use Cases
    uc_resp = client.get(f"/api/v1/projects/{proj_id}/requirements-metadata/use-cases", headers=headers)
    assert len(uc_resp.json()) > 0
    assert len(uc_resp.json()[0]["requirements"]) > 0 # UseCase maps to Requirements

    # 3. Verify User Stories
    us_resp = client.get(f"/api/v1/projects/{proj_id}/requirements-metadata/user-stories", headers=headers)
    assert len(us_resp.json()) > 0
    assert len(us_resp.json()[0]["acceptance_criteria"]) > 0 # Stories contain criteria


def test_project_multi_tenant_isolation(client: TestClient):
    # Owner A creates Project A
    create_user(client, "Owner A", "ownera@example.com")
    headers_a = get_headers(login_user(client, "ownera@example.com"))
    _, proj_a = create_org_and_proj(client, headers_a)

    # Owner B creates Project B
    create_user(client, "Owner B", "ownerb@example.com")
    headers_b = get_headers(login_user(client, "ownerb@example.com"))
    _, proj_b = create_org_and_proj(client, headers_b)

    # Create Requirement in Project A
    req_a = client.post(
        f"/api/v1/projects/{proj_a}/requirements",
        json={
            "requirement_code": "FR-001",
            "title": "SOS Project A",
            "description": "Strict isolation limit A",
            "requirement_type": "FUNCTIONAL",
            "priority": "HIGH"
        },
        headers=headers_a
    ).json()

    # Owner B attempts to access Project A's requirement directly (should fail)
    resp = client.get(f"/api/v1/projects/{proj_a}/requirements/{req_a['id']}", headers=headers_b)
    assert resp.status_code == status.HTTP_403_FORBIDDEN
