import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.db import session
from app.db.test_safety import (
    UnsafeTestDatabaseError,
    validate_test_database_url,
)

pytestmark = pytest.mark.hermetic

BACKEND_DIR = Path(__file__).resolve().parents[2]
PRIMARY_URL = "postgresql+asyncpg://postgres:secret@localhost:5432/disasterforge"
TEST_URL = "postgresql+asyncpg://postgres:secret@localhost:5432/disasterforge_test"


def test_accepts_dedicated_test_database():
    parsed = validate_test_database_url(TEST_URL, PRIMARY_URL)

    assert parsed.drivername == "postgresql+asyncpg"
    assert parsed.database == "disasterforge_test"


def test_requires_explicit_test_database_url():
    with pytest.raises(UnsafeTestDatabaseError, match="TEST_DATABASE_URL is required"):
        validate_test_database_url(None, PRIMARY_URL)


def test_rejects_database_without_test_suffix():
    with pytest.raises(UnsafeTestDatabaseError, match="must end with '_test'"):
        validate_test_database_url(
            "postgresql+asyncpg://postgres:secret@localhost:5432/disasterforge",
            PRIMARY_URL,
        )


def test_rejects_primary_database_even_with_test_suffix():
    primary_url = "postgresql+asyncpg://postgres:secret@localhost:5432/disasterforge_test"

    with pytest.raises(UnsafeTestDatabaseError, match="primary application database"):
        validate_test_database_url(TEST_URL, primary_url)


@pytest.mark.parametrize("database_name", ["postgres", "template0", "template1"])
def test_rejects_postgres_system_databases(database_name):
    with pytest.raises(UnsafeTestDatabaseError, match="system database"):
        validate_test_database_url(
            f"postgresql+asyncpg://postgres:secret@localhost:5432/{database_name}",
            PRIMARY_URL,
        )


def test_rejects_engine_connected_to_different_database():
    with pytest.raises(UnsafeTestDatabaseError, match="test engine is not connected"):
        validate_test_database_url(
            TEST_URL,
            PRIMARY_URL,
            "postgresql+asyncpg://postgres:secret@localhost:5432/disasterforge",
        )


@pytest.mark.parametrize(
    "engine_url",
    [
        "postgresql+asyncpg://postgres:secret@db:5432/disasterforge_test",
        "postgresql+asyncpg://postgres:secret@localhost:5433/disasterforge_test",
        "postgresql+asyncpg://postgres:secret@localhost:5432/other_test",
    ],
)
def test_rejects_engine_identity_mismatch(engine_url):
    with pytest.raises(UnsafeTestDatabaseError, match="test engine is not connected"):
        validate_test_database_url(TEST_URL, PRIMARY_URL, engine_url)


def test_accepts_engine_identity_with_implicit_default_port():
    validate_test_database_url(
        TEST_URL,
        PRIMARY_URL,
        "postgresql+asyncpg://postgres:secret@localhost/disasterforge_test",
    )


def test_accepts_docker_host_test_identity():
    docker_primary = "postgresql+asyncpg://postgres:secret@db:5432/disasterforge"
    docker_test = "postgresql+asyncpg://postgres:secret@db:5432/disasterforge_test"

    validate_test_database_url(docker_test, docker_primary, docker_test)


@pytest.mark.parametrize(
    "malformed_url",
    [
        "not-a-url",
        "postgresql+asyncpg://[::1",
    ],
)
def test_rejects_malformed_test_database_url(malformed_url):
    with pytest.raises(UnsafeTestDatabaseError, match="malformed"):
        validate_test_database_url(malformed_url, PRIMARY_URL)


def test_rejects_malformed_primary_database_url():
    with pytest.raises(UnsafeTestDatabaseError, match="DATABASE_URL URL is malformed"):
        validate_test_database_url(TEST_URL, "not-a-url")


def test_rejects_unsafe_database_identifier():
    with pytest.raises(UnsafeTestDatabaseError, match="simple PostgreSQL identifier"):
        validate_test_database_url(
            'postgresql+asyncpg://postgres:secret@localhost:5432/disasterforge_test";DROP',
            PRIMARY_URL,
        )


def test_normalizes_plain_postgresql_url():
    parsed = validate_test_database_url(
        "postgresql://postgres:secret@localhost:5432/disasterforge_test",
        PRIMARY_URL,
    )

    assert parsed.drivername == "postgresql+asyncpg"


def test_rejects_url_without_database_name():
    with pytest.raises(UnsafeTestDatabaseError, match="must include a database name"):
        validate_test_database_url(
            "postgresql+asyncpg://postgres:secret@localhost:5432",
            PRIMARY_URL,
        )


def test_session_selects_test_database_under_pytest(monkeypatch):
    monkeypatch.setattr(session.settings, "TEST_DATABASE_URL", TEST_URL)

    assert session._runtime_database_url() == TEST_URL


def test_session_falls_back_to_primary_only_when_test_database_is_unset(monkeypatch):
    monkeypatch.setattr(session.settings, "TEST_DATABASE_URL", None)

    assert session._runtime_database_url() == session.settings.async_database_url


def test_normal_application_execution_uses_primary_database_without_pytest():
    environment = os.environ.copy()
    environment["DATABASE_URL"] = PRIMARY_URL
    environment["TEST_DATABASE_URL"] = TEST_URL
    script = (
        "from app.db.session import _runtime_database_url, settings\n"
        "print('PRIMARY' if _runtime_database_url() == settings.async_database_url "
        "else 'TEST')\n"
    )

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(BACKEND_DIR),
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.strip() == "PRIMARY"
