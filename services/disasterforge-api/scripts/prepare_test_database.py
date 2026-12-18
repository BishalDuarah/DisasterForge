"""Create and migrate the dedicated DisasterForge test database.

The test suite truncates tables between tests. This script refuses to target
the primary application database or any database whose name does not end in
``_test``. The maintenance database must be a simple identifier and must not
name the primary application database. It creates the test database when
missing and then runs the Alembic migrations against it.

Usage (from services/disasterforge-api):
    python scripts/prepare_test_database.py

Requires TEST_DATABASE_URL to point at a dedicated database, for example:
    postgresql+asyncpg://postgres:password@localhost:5432/disasterforge_test
"""

import argparse
import asyncio
import os
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import asyncpg  # noqa: E402
from sqlalchemy.engine import URL  # noqa: E402

from app.core.config import normalize_async_database_url, settings  # noqa: E402
from app.db.test_safety import (  # noqa: E402
    UnsafeTestDatabaseError,
    database_name_from_url,
    validate_database_identifier,
    validate_test_database_url,
)


def _connection_kwargs(url: URL, database: str) -> dict:
    return {
        "host": url.host or "localhost",
        "port": url.port or 5432,
        "user": url.username,
        "password": url.password,
        "database": database,
    }


def validate_maintenance_database(
    maintenance_database: str,
    primary_database_url: str,
) -> str:
    validate_database_identifier(
        maintenance_database,
        label="Maintenance database",
    )
    primary_database_name = database_name_from_url(
        normalize_async_database_url(primary_database_url)
    )
    if maintenance_database.lower() == primary_database_name.lower():
        raise UnsafeTestDatabaseError(
            "--maintenance-database must not target the primary application database."
        )
    return maintenance_database


async def _create_database_if_missing(test_url: URL, maintenance_database: str) -> None:
    database_name = test_url.database
    maintenance_url = test_url.set(database=maintenance_database)
    connection = await asyncpg.connect(
        **_connection_kwargs(maintenance_url, maintenance_database)
    )
    try:
        exists = await connection.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1",
            database_name,
        )
        if exists:
            print(f"TEST_DATABASE_EXISTS | {database_name}")
            return

        await connection.execute(f'CREATE DATABASE "{database_name}"')
        print(f"TEST_DATABASE_CREATED | {database_name}")
    finally:
        await connection.close()


def _run_migrations(test_database_url: str) -> None:
    environment = os.environ.copy()
    environment["DATABASE_URL"] = test_database_url
    environment.pop("TEST_DATABASE_URL", None)
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env=environment,
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create and migrate the dedicated test database."
    )
    parser.add_argument(
        "--maintenance-database",
        default="postgres",
        help="Database used to create the test database when missing.",
    )
    parser.add_argument(
        "--skip-migrations",
        action="store_true",
        help="Create the test database without running Alembic migrations.",
    )
    args = parser.parse_args()

    test_url = validate_test_database_url(
        settings.async_test_database_url,
        settings.async_database_url,
    )
    maintenance_database = validate_maintenance_database(
        args.maintenance_database,
        settings.async_database_url,
    )

    asyncio.run(_create_database_if_missing(test_url, maintenance_database))

    if not args.skip_migrations:
        _run_migrations(settings.async_test_database_url)
        print("TEST_DATABASE_MIGRATED | head")


if __name__ == "__main__":
    main()
