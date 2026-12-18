import pytest
from fastapi import status
from fastapi.testclient import TestClient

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


# =====================================================================
# 1. AUTHENTICATION TESTS
# =====================================================================

def test_auth_register_success(client: TestClient):
    user = create_user(client, "Test User", "test@example.com")
    assert user["name"] == "Test User"
    assert user["email"] == "test@example.com"
    assert "password" not in user
    assert "password_hash" not in user

def test_auth_register_duplicate_email(client: TestClient):
    create_user(client, "User One", "dup@example.com")
    response = client.post(
        "/api/v1/auth/register",
        json={"name": "User Two", "email": "dup@example.com", "password": "password123"}
    )
    assert response.status_code == status.HTTP_409_CONFLICT

def test_auth_login_success(client: TestClient):
    create_user(client, "Test User", "login@example.com")
    token = login_user(client, "login@example.com")
    assert "access_token" in token
    assert token["token_type"] == "bearer"

def test_auth_login_incorrect_password(client: TestClient):
    create_user(client, "Test User", "wrongpass@example.com")
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "wrongpass@example.com", "password": "wrong_password"}
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert response.json()["detail"] == "Invalid email or password."

def test_auth_me_authenticated(client: TestClient):
    create_user(client, "Test User", "me@example.com")
    token = login_user(client, "me@example.com")

    response = client.get("/api/v1/auth/me", headers=get_headers(token))
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["email"] == "me@example.com"

def test_auth_me_unauthenticated(client: TestClient):
    response = client.get("/api/v1/auth/me")
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


# =====================================================================
# 2. ORGANIZATION TESTS
# =====================================================================

def test_organization_create_and_ownership(client: TestClient):
    create_user(client, "Creator", "creator@example.com")
    token = login_user(client, "creator@example.com")
    headers = get_headers(token)

    # Create Org
    response = client.post(
        "/api/v1/organizations",
        json={"name": "Assam Disaster Management", "description": "Regional state department"},
        headers=headers
    )
    assert response.status_code == status.HTTP_201_CREATED
    org = response.json()
    assert org["name"] == "Assam Disaster Management"
    org_id = org["id"]

    # Verify creator is OWNER
    members_resp = client.get(f"/api/v1/organizations/{org_id}/members", headers=headers)
    assert members_resp.status_code == status.HTTP_200_OK
    members = members_resp.json()
    assert len(members) == 1
    assert members[0]["role"] == "OWNER"
    assert members[0]["email"] == "creator@example.com"

def test_organization_multi_tenant_isolation(client: TestClient):
    # User A
    create_user(client, "User A", "usera@example.com")
    token_a = login_user(client, "usera@example.com")

    # User B
    create_user(client, "User B", "userb@example.com")
    token_b = login_user(client, "userb@example.com")

    # User A creates Org
    resp_create = client.post(
        "/api/v1/organizations",
        json={"name": "User A Org"},
        headers=get_headers(token_a)
    )
    org_id = resp_create.json()["id"]

    # User B lists organizations (should be empty)
    resp_list_b = client.get("/api/v1/organizations", headers=get_headers(token_b))
    assert len(resp_list_b.json()) == 0

    # User B attempts to access Org A directly (should fail)
    resp_get_b = client.get(f"/api/v1/organizations/{org_id}", headers=get_headers(token_b))
    assert resp_get_b.status_code == status.HTTP_403_FORBIDDEN

def test_organization_update_permissions(client: TestClient):
    create_user(client, "Owner", "owner@example.com")
    token_owner = login_user(client, "owner@example.com")

    create_user(client, "Member", "member@example.com")
    user_m = user_repository_get_id_by_email_mock(client, "member@example.com")
    token_m = login_user(client, "member@example.com")

    # Create Org
    org_resp = client.post("/api/v1/organizations", json={"name": "Org"}, headers=get_headers(token_owner))
    org_id = org_resp.json()["id"]

    # Add member as MEMBER
    client.post(
        f"/api/v1/organizations/{org_id}/members",
        json={"user_id": user_m, "role": "MEMBER"},
        headers=get_headers(token_owner)
    )

    # Member attempts to patch Org (should fail)
    patch_resp = client.patch(
        f"/api/v1/organizations/{org_id}",
        json={"name": "Updated Org"},
        headers=get_headers(token_m)
    )
    assert patch_resp.status_code == status.HTTP_403_FORBIDDEN

    # Owner patches Org (should succeed)
    patch_owner = client.patch(
        f"/api/v1/organizations/{org_id}",
        json={"name": "Updated Org"},
        headers=get_headers(token_owner)
    )
    assert patch_owner.status_code == status.HTTP_200_OK
    assert patch_owner.json()["name"] == "Updated Org"

def test_organization_member_last_owner_deletion_guard(client: TestClient):
    create_user(client, "Owner", "owner@example.com")
    token = login_user(client, "owner@example.com")
    user_id = user_repository_get_id_by_email_mock(client, "owner@example.com")

    org_resp = client.post("/api/v1/organizations", json={"name": "Org"}, headers=get_headers(token))
    org_id = org_resp.json()["id"]

    # Attempt to delete the only owner (should be rejected)
    del_resp = client.delete(
        f"/api/v1/organizations/{org_id}/members/{user_id}",
        headers=get_headers(token)
    )
    assert del_resp.status_code == status.HTTP_400_BAD_REQUEST
    assert "Cannot remove the last OWNER" in del_resp.json()["detail"]


# =====================================================================
# 3. PROJECT TESTS
# =====================================================================

def test_project_create_and_ownership(client: TestClient):
    create_user(client, "Owner", "owner@example.com")
    token = login_user(client, "owner@example.com")
    headers = get_headers(token)

    # Create Org
    org_id = client.post("/api/v1/organizations", json={"name": "Org"}, headers=headers).json()["id"]

    # Create Project
    proj_resp = client.post(
        "/api/v1/projects",
        json={"name": "FloodShield", "description": "PoC project", "disaster_type": "flood", "organization_id": org_id},
        headers=headers
    )
    assert proj_resp.status_code == status.HTTP_201_CREATED
    project = proj_resp.json()
    assert project["name"] == "FloodShield"
    assert project["status"] == "ACTIVE"
    proj_id = project["id"]

    # Verify project creator is project OWNER
    members_resp = client.get(f"/api/v1/projects/{proj_id}/members", headers=headers)
    assert members_resp.status_code == status.HTTP_200_OK
    members = members_resp.json()
    assert len(members) == 1
    assert members[0]["role"] == "OWNER"

def test_project_requires_organization_membership(client: TestClient):
    create_user(client, "Owner", "owner@example.com")
    token_owner = login_user(client, "owner@example.com")

    create_user(client, "Stranger", "stranger@example.com")
    token_stranger = login_user(client, "stranger@example.com")

    # Owner creates Org
    org_id = client.post("/api/v1/organizations", json={"name": "Org"}, headers=get_headers(token_owner)).json()["id"]

    # Stranger attempts to create project in Org (should be rejected)
    proj_resp = client.post(
        "/api/v1/projects",
        json={"name": "StrangerProj", "description": "No access", "disaster_type": "flood", "organization_id": org_id},
        headers=get_headers(token_stranger)
    )
    assert proj_resp.status_code == status.HTTP_403_FORBIDDEN

def test_project_list_isolation(client: TestClient):
    create_user(client, "Owner A", "ownera@example.com")
    token_a = login_user(client, "ownera@example.com")

    create_user(client, "Owner B", "ownerb@example.com")
    token_b = login_user(client, "ownerb@example.com")

    org_a = client.post("/api/v1/organizations", json={"name": "Org A"}, headers=get_headers(token_a)).json()["id"]
    org_b = client.post("/api/v1/organizations", json={"name": "Org B"}, headers=get_headers(token_b)).json()["id"]

    client.post(
        "/api/v1/projects",
        json={"name": "Proj A", "disaster_type": "flood", "organization_id": org_a},
        headers=get_headers(token_a)
    )

    # Owner B lists projects (should see 0)
    list_b = client.get("/api/v1/projects", headers=get_headers(token_b))
    assert len(list_b.json()) == 0

def test_project_archive(client: TestClient):
    create_user(client, "Owner", "owner@example.com")
    token = login_user(client, "owner@example.com")
    headers = get_headers(token)

    org_id = client.post("/api/v1/organizations", json={"name": "Org"}, headers=headers).json()["id"]
    proj_id = client.post(
        "/api/v1/projects",
        json={"name": "Proj", "disaster_type": "flood", "organization_id": org_id},
        headers=headers
    ).json()["id"]

    archive_resp = client.post(f"/api/v1/projects/{proj_id}/archive", headers=headers)
    assert archive_resp.status_code == status.HTTP_200_OK
    assert archive_resp.json()["status"] == "ARCHIVED"


# =====================================================================
# 4. PROJECT MEMBERSHIP TESTS
# =====================================================================

def test_project_member_requires_org_membership_boundary(client: TestClient):
    create_user(client, "Owner", "owner@example.com")
    token_owner = login_user(client, "owner@example.com")
    headers_owner = get_headers(token_owner)

    create_user(client, "Stranger", "stranger@example.com")
    stranger_id = user_repository_get_id_by_email_mock(client, "stranger@example.com")

    org_id = client.post("/api/v1/organizations", json={"name": "Org"}, headers=headers_owner).json()["id"]
    proj_id = client.post(
        "/api/v1/projects",
        json={"name": "Proj", "disaster_type": "flood", "organization_id": org_id},
        headers=headers_owner
    ).json()["id"]

    # Try to add stranger to Project who is NOT member of Org (should fail)
    add_resp = client.post(
        f"/api/v1/projects/{proj_id}/members",
        json={"user_id": stranger_id, "role": "DEVELOPER"},
        headers=headers_owner
    )
    assert add_resp.status_code == status.HTTP_400_BAD_REQUEST
    assert "must be a member of the parent organization" in add_resp.json()["detail"]


# Helper function to get UUID by email
def user_repository_get_id_by_email_mock(client: TestClient, email: str) -> str:
    # Use login me to fetch the UUID for a user
    token = login_user(client, email)
    me_resp = client.get("/api/v1/auth/me", headers=get_headers(token))
    return me_resp.json()["id"]
