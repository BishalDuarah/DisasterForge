import pytest
import uuid
from fastapi import status
from fastapi.testclient import TestClient
from app.core.config import settings

# Enforce mock LLM provider for tests
settings.LLM_PROVIDER = "mock"

# Helper functions from test_sprint1 & test_sprint2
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

def create_org_and_proj(client: TestClient, owner_headers):
    org = client.post("/api/v1/organizations", json={"name": "Org"}, headers=owner_headers).json()
    proj = client.post(
        "/api/v1/projects",
        json={"name": "FloodShield", "description": "Flood App", "disaster_type": "flood", "organization_id": org["id"]},
        headers=owner_headers
    ).json()
    return org["id"], proj["id"]

# =====================================================================
# 1. ACCESS CONTROL & TENANT ISOLATION TESTS
# =====================================================================

def test_architecture_access_control(client: TestClient):
    # Owner A
    create_user(client, "Owner A", "ownera_s3@example.com")
    headers_a = get_headers(login_user(client, "ownera_s3@example.com"))
    org_a, proj_a = create_org_and_proj(client, headers_a)

    # Stranger B
    create_user(client, "Stranger B", "strangerb_s3@example.com")
    headers_b = get_headers(login_user(client, "strangerb_s3@example.com"))

    # Attempt to list architectures of Project A
    res = client.get(f"/api/v1/projects/{proj_a}/architectures", headers=headers_b)
    assert res.status_code == status.HTTP_403_FORBIDDEN

    # Attempt to call analyze in Project A
    res = client.post(f"/api/v1/projects/{proj_a}/architectures/analyze", json={"user_request": "Propose monolithic setup"}, headers=headers_b)
    assert res.status_code == status.HTTP_403_FORBIDDEN

    # Guessing UUID tenant isolation check
    fake_arch_id = str(uuid.uuid4())
    res = client.get(f"/api/v1/projects/{proj_a}/architectures/{fake_arch_id}", headers=headers_b)
    assert res.status_code == status.HTTP_403_FORBIDDEN

# =====================================================================
# 2. REQUIRED INPUT: APPROVED REQUIREMENTS ONLY
# =====================================================================

def test_approved_requirements_gating(client: TestClient):
    # Setup project
    create_user(client, "Owner C", "ownerc_s3@example.com")
    headers = get_headers(login_user(client, "ownerc_s3@example.com"))
    org, proj = create_org_and_proj(client, headers)

    # 1. No requirements in database -> Fail
    res = client.post(f"/api/v1/projects/{proj}/architectures/analyze", json={"user_request": "Test request"}, headers=headers)
    assert res.status_code == status.HTTP_400_BAD_REQUEST
    assert "at least one approved requirement" in res.json()["detail"]

    # 2. Insert draft requirement -> Still fail
    req_draft = client.post(f"/api/v1/projects/{proj}/requirements", json={
        "requirement_code": "FR-001",
        "title": "SOS triggers",
        "description": "Draft SOS reporting description",
        "requirement_type": "FUNCTIONAL",
        "priority": "HIGH"
    }, headers=headers).json()

    res = client.post(f"/api/v1/projects/{proj}/architectures/analyze", json={"user_request": "Test request"}, headers=headers)
    assert res.status_code == status.HTTP_400_BAD_REQUEST

    # 3. Approve requirement -> Success
    client.post(f"/api/v1/projects/{proj}/requirements/{req_draft['id']}/approve", headers=headers)

    res = client.post(f"/api/v1/projects/{proj}/architectures/analyze", json={"user_request": "Test request"}, headers=headers)
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["status"] == "GENERATED"

# =====================================================================
# 3. GENERATION LIFECYCLE & FAILURE PERSISTENCE
# =====================================================================

def test_generation_lifecycle_and_failure(client: TestClient):
    create_user(client, "Owner D", "ownerd_s3@example.com")
    headers = get_headers(login_user(client, "ownerd_s3@example.com"))
    org, proj = create_org_and_proj(client, headers)

    # Add and approve requirement
    req = client.post(f"/api/v1/projects/{proj}/requirements", json={
        "requirement_code": "FR-001",
        "title": "SOS triggers",
        "description": "Draft SOS reporting description",
        "requirement_type": "FUNCTIONAL",
        "priority": "HIGH"
    }, headers=headers).json()
    client.post(f"/api/v1/projects/{proj}/requirements/{req['id']}/approve", headers=headers)

    # 1. Success Run
    res = client.post(f"/api/v1/projects/{proj}/architectures/analyze", json={"user_request": "Propose monorepo"}, headers=headers)
    assert res.status_code == status.HTTP_200_OK
    success_gen_id = res.json()["generation_id"]
    arch_id = res.json()["architecture_id"]

    # Verify history listing
    history = client.get(f"/api/v1/projects/{proj}/architectures/generations", headers=headers).json()
    assert len(history) == 1
    assert history[0]["status"] == "GENERATED"
    assert history[0]["id"] == success_gen_id
    assert history[0]["architecture_id"] == arch_id

    # 2. Trigger Failure Payload Run
    res_fail = client.post(
        f"/api/v1/projects/{proj}/architectures/analyze",
        json={"user_request": "Trigger failure payload"},
        headers=headers
    )
    assert res_fail.status_code == status.HTTP_502_BAD_GATEWAY

    # Verify failed generation run remains persisted in audit log
    history2 = client.get(f"/api/v1/projects/{proj}/architectures/generations", headers=headers).json()
    assert len(history2) == 2
    failed_run = next(g for g in history2 if g["status"] == "FAILED")
    assert failed_run["error_code"] == "LLMProviderError"
    assert "Simulated LLM provider failure" in failed_run["error_message"]
    # Check that failed generation did not leave any partial architecture version
    assert failed_run["architecture_id"] is None

# =====================================================================
# 4. TRACEABILITY COVERAGE & REQUIREMENT SNAPSHOTS
# =====================================================================

def test_traceability_coverage_and_snapshot(client: TestClient):
    create_user(client, "Owner E", "ownere_s3@example.com")
    headers = get_headers(login_user(client, "ownere_s3@example.com"))
    org, proj = create_org_and_proj(client, headers)

    # Add and approve requirement
    req = client.post(f"/api/v1/projects/{proj}/requirements", json={
        "requirement_code": "FR-001",
        "title": "Citizen alerts",
        "description": "Allows dispatchers to push notification bulletins.",
        "requirement_type": "FUNCTIONAL",
        "priority": "HIGH"
    }, headers=headers).json()
    client.post(f"/api/v1/projects/{proj}/requirements/{req['id']}/approve", headers=headers)

    # Analyze
    res = client.post(f"/api/v1/projects/{proj}/architectures/analyze", json={"user_request": "Alert system architectural routing"}, headers=headers).json()
    arch_id = res["architecture_id"]
    gen_id = res["generation_id"]

    # 1. Verify coverage API
    cov_resp = client.get(f"/api/v1/projects/{proj}/architectures/{arch_id}/coverage", headers=headers).json()
    # Mock analysis returns mapping for FR-001, so 1 out of 1 approved requirements are mapped
    assert cov_resp["coverage_percentage"] == 100.0

    # 2. Verify generation requirement snapshot is preserved
    gen_resp = client.get(f"/api/v1/projects/{proj}/architectures/generations/{gen_id}", headers=headers).json()
    snapshot = gen_resp["approved_requirement_snapshot"]
    assert len(snapshot) == 1
    assert snapshot[0]["requirement_code"] == "FR-001"
    assert snapshot[0]["title"] == "Citizen alerts"

# =====================================================================
# 5. VERSIONING & IMMUTABILITY
# =====================================================================

def test_versioning_and_immutability(client: TestClient):
    create_user(client, "Owner F", "ownerf_s3@example.com")
    headers = get_headers(login_user(client, "ownerf_s3@example.com"))
    org, proj = create_org_and_proj(client, headers)

    # Add and approve requirement
    req = client.post(f"/api/v1/projects/{proj}/requirements", json={
        "requirement_code": "FR-001",
        "title": "Incidents table map",
        "description": "Citizen SOS broadcast dispatcher list mapping.",
        "requirement_type": "FUNCTIONAL",
        "priority": "CRITICAL"
    }, headers=headers).json()
    client.post(f"/api/v1/projects/{proj}/requirements/{req['id']}/approve", headers=headers)

    # 1. Run Generation 1 -> Architecture v1 (status = DRAFT)
    res1 = client.post(f"/api/v1/projects/{proj}/architectures/analyze", json={"user_request": "Propose v1 setup"}, headers=headers).json()
    arch_id1 = res1["architecture_id"]

    arch1 = client.get(f"/api/v1/projects/{proj}/architectures/{arch_id1}", headers=headers).json()
    assert arch1["version"] == 1
    assert arch1["status"] == "DRAFT"

    # Edit component in draft -> OK
    comp_id = arch1["components"][0]["id"]
    res_edit = client.patch(
        f"/api/v1/projects/{proj}/architectures/{arch_id1}/components/{comp_id}",
        json={"name": "Refined Portal", "technology": "Next.js"},
        headers=headers
    )
    assert res_edit.status_code == status.HTTP_200_OK
    assert res_edit.json()["source"] == "AI_REFINED"

    # 2. Approve Architecture v1
    res_app = client.post(f"/api/v1/projects/{proj}/architectures/{arch_id1}/approve", headers=headers)
    assert res_app.status_code == status.HTTP_200_OK
    assert res_app.json()["status"] == "APPROVED"
    assert res_app.json()["approved_by"] is not None

    # 3. Attempt to mutate approved v1 -> Forbidden / Immutable (HTTP 409)
    res_bad_edit = client.patch(
        f"/api/v1/projects/{proj}/architectures/{arch_id1}/components/{comp_id}",
        json={"name": "Portal v2"},
        headers=headers
    )
    assert res_bad_edit.status_code == status.HTTP_409_CONFLICT

    # 4. Run Generation 2 -> Architecture v2 (starts as DRAFT, v1 remains APPROVED & untouched)
    res2 = client.post(f"/api/v1/projects/{proj}/architectures/analyze", json={"user_request": "Propose v2 setup"}, headers=headers).json()
    arch_id2 = res2["architecture_id"]

    arch2 = client.get(f"/api/v1/projects/{proj}/architectures/{arch_id2}", headers=headers).json()
    assert arch2["version"] == 2
    assert arch2["status"] == "DRAFT"

    # Verify version 1 remains APPROVED in project list
    arch_list = client.get(f"/api/v1/projects/{proj}/architectures", headers=headers).json()
    assert len(arch_list) == 2
    v1_record = next(a for a in arch_list if a["version"] == 1)
    assert v1_record["status"] == "APPROVED"

# =====================================================================
# 6. HUMAN-IN-THE-LOOP APPROVAL ROLES
# =====================================================================

def test_approval_roles(client: TestClient):
    create_user(client, "Owner G", "ownerg_s3@example.com")
    headers_owner = get_headers(login_user(client, "ownerg_s3@example.com"))
    org, proj = create_org_and_proj(client, headers_owner)

    # Add and approve requirement
    req = client.post(f"/api/v1/projects/{proj}/requirements", json={
        "requirement_code": "FR-001",
        "title": "SOS triggers",
        "description": "Draft SOS reporting description",
        "requirement_type": "FUNCTIONAL",
        "priority": "HIGH"
    }, headers=headers_owner).json()
    client.post(f"/api/v1/projects/{proj}/requirements/{req['id']}/approve", headers=headers_owner)

    # Generate draft architecture
    res = client.post(f"/api/v1/projects/{proj}/architectures/analyze", json={"user_request": "Roles verification"}, headers=headers_owner).json()
    arch_id = res["architecture_id"]

    # Register a DEVELOPER
    create_user(client, "Developer H", "devh_s3@example.com")
    token_dev = login_user(client, "devh_s3@example.com")
    dev_headers = get_headers(token_dev)
    dev_uid = me_uid = client.get("/api/v1/auth/me", headers=dev_headers).json()["id"]

    # Assign DEVELOPER role in project
    client.post(f"/api/v1/projects/{proj}/members", json={
        "user_id": dev_uid,
        "role": "DEVELOPER"
    }, headers=headers_owner)

    # 1. DEVELOPER tries to approve architecture -> Reject (HTTP 403)
    res_bad = client.post(f"/api/v1/projects/{proj}/architectures/{arch_id}/approve", headers=dev_headers)
    assert res_bad.status_code == status.HTTP_403_FORBIDDEN

    # 2. OWNER approves architecture -> Success (HTTP 200)
    res_ok = client.post(f"/api/v1/projects/{proj}/architectures/{arch_id}/approve", headers=headers_owner)
    assert res_ok.status_code == status.HTTP_200_OK
