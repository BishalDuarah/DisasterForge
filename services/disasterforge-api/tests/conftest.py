import sys
from pathlib import Path

# Add ai-engine path to python sys.path before imports
ai_engine_path = Path(__file__).resolve().parent.parent.parent / "services" / "ai-engine"
if ai_engine_path.exists() and str(ai_engine_path) not in sys.path:
    sys.path.append(str(ai_engine_path))

import pytest
import asyncio
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.core.config import settings
from app.db.test_safety import validate_test_database_url
from app.main import app
from app.db.session import engine


HERMETIC_MARKER = "hermetic"


def _assert_safe_test_database() -> None:
    validate_test_database_url(
        settings.async_test_database_url,
        settings.async_database_url,
        engine.url,
    )


def _is_hermetic(item) -> bool:
    return item.get_closest_marker(HERMETIC_MARKER) is not None


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item) -> None:
    if not _is_hermetic(item):
        _assert_safe_test_database()


async def _clean_db():
    """
    Asynchronously truncates all tables, cascading to clean dependencies,
    and disposes the async engine pool to prevent event loop connection pollution.
    """
    async with engine.begin() as conn:
        await conn.execute(
            text("TRUNCATE application_templates, technology_profiles, project_memberships, projects, organization_memberships, organizations, users CASCADE;")
        )
    # Dispose pool to clean connections bound to this loop
    await engine.dispose()

@pytest.fixture(autouse=True)
def clean_db_fixture(request):
    """
    Automatically cleans the dedicated test database before each database-backed
    test case. Hermetic tests opt out via the ``hermetic`` marker.
    """
    if _is_hermetic(request.node):
        yield
        return
    _assert_safe_test_database()
    asyncio.run(_clean_db())
    yield

@pytest.fixture
def client() -> TestClient:
    """
    Provides a synchronous TestClient for routing checks.
    """
    return TestClient(app)
