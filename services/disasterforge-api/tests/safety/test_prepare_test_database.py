import sys
from unittest.mock import AsyncMock, Mock

import pytest

from app.core.config import settings
from app.db.test_safety import UnsafeTestDatabaseError
from scripts import prepare_test_database

pytestmark = pytest.mark.hermetic

PRIMARY_URL = "postgresql+asyncpg://postgres:secret@localhost:5432/disasterforge"
TEST_URL = "postgresql+asyncpg://postgres:secret@localhost:5432/disasterforge_test"


def _configure_urls(monkeypatch):
    monkeypatch.setattr(settings, "DATABASE_URL", PRIMARY_URL)
    monkeypatch.setattr(settings, "TEST_DATABASE_URL", TEST_URL)


def _forbid_connection(monkeypatch):
    connect = AsyncMock(side_effect=AssertionError("database connection attempted"))
    monkeypatch.setattr(prepare_test_database.asyncpg, "connect", connect)
    return connect


def _forbid_migrations(monkeypatch):
    migrations = Mock(side_effect=AssertionError("migrations attempted"))
    monkeypatch.setattr(prepare_test_database, "_run_migrations", migrations)
    return migrations


def test_rejects_primary_maintenance_database_before_connect(monkeypatch):
    _configure_urls(monkeypatch)
    connect = _forbid_connection(monkeypatch)
    migrations = _forbid_migrations(monkeypatch)
    monkeypatch.setattr(
        sys,
        "argv",
        ["prepare_test_database.py", "--maintenance-database", "DisasterForge"],
    )

    with pytest.raises(UnsafeTestDatabaseError, match="primary application database"):
        prepare_test_database.main()

    connect.assert_not_called()
    migrations.assert_not_called()


def test_rejects_invalid_maintenance_database_identifier_before_connect(monkeypatch):
    _configure_urls(monkeypatch)
    connect = _forbid_connection(monkeypatch)
    monkeypatch.setattr(
        sys,
        "argv",
        ["prepare_test_database.py", "--maintenance-database", "postgres;DROP"],
    )

    with pytest.raises(UnsafeTestDatabaseError, match="simple PostgreSQL identifier"):
        prepare_test_database.main()

    connect.assert_not_called()


def test_rejects_invalid_test_url_before_maintenance_or_connection(monkeypatch):
    monkeypatch.setattr(settings, "DATABASE_URL", PRIMARY_URL)
    monkeypatch.setattr(settings, "TEST_DATABASE_URL", PRIMARY_URL)
    connect = _forbid_connection(monkeypatch)
    monkeypatch.setattr(
        sys,
        "argv",
        ["prepare_test_database.py", "--maintenance-database", "postgres"],
    )

    with pytest.raises(UnsafeTestDatabaseError, match="must end with '_test'"):
        prepare_test_database.main()

    connect.assert_not_called()


def test_default_postgres_maintenance_database_is_allowed():
    assert (
        prepare_test_database.validate_maintenance_database("postgres", PRIMARY_URL)
        == "postgres"
    )


def test_primary_maintenance_database_is_rejected_case_insensitively():
    with pytest.raises(UnsafeTestDatabaseError, match="primary application database"):
        prepare_test_database.validate_maintenance_database(
            "DisasterForge",
            PRIMARY_URL,
        )
