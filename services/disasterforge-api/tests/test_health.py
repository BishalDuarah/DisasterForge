import pytest
from unittest.mock import AsyncMock, MagicMock
from fastapi import status
from fastapi.testclient import TestClient
from app.db.session import get_db

def test_root_endpoint(client: TestClient):
    """
    Tests that the root GET / endpoint identifies the service correctly.
    """
    response = client.get("/")
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["service"] == "disasterforge-api"
    assert "version" in data

def test_liveness_endpoint(client: TestClient):
    """
    Tests that GET /api/v1/health returns 200 OK liveness status.
    """
    response = client.get("/api/v1/health")
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "disasterforge-api"
    assert "version" in data

def test_readiness_endpoint_success(client: TestClient):
    """
    Tests that GET /api/v1/health/ready returns 200 and connected status
    when the database query succeeds.
    """
    mock_db = AsyncMock()
    mock_db.execute.return_value = MagicMock()

    async def override_get_db():
        yield mock_db

    from app.main import app
    app.dependency_overrides[get_db] = override_get_db

    try:
        response = client.get("/api/v1/health/ready")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["status"] == "ready"
        assert data["database"] == "connected"
        assert data["service"] == "disasterforge-api"
    finally:
        app.dependency_overrides.clear()

def test_readiness_endpoint_failure(client: TestClient):
    """
    Tests that GET /api/v1/health/ready returns 503 and disconnected status
    when the database query raises an exception.
    """
    mock_db = AsyncMock()
    mock_db.execute.side_effect = Exception("Connection refused by host")

    async def override_get_db():
        yield mock_db

    from app.main import app
    app.dependency_overrides[get_db] = override_get_db

    try:
        response = client.get("/api/v1/health/ready")
        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        data = response.json()
        detail = data["detail"]
        assert detail["status"] == "unready"
        assert detail["database"] == "disconnected"
        assert "Connection refused by host" in detail["error"]
    finally:
        app.dependency_overrides.clear()
