import re

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from app.core.config import normalize_async_database_url

TEST_DATABASE_SUFFIX = "_test"
_SYSTEM_DATABASES = frozenset({"postgres", "template0", "template1"})
_DATABASE_NAME_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


class UnsafeTestDatabaseError(RuntimeError):
    pass


def _parse_database_url(database_url: str | URL, *, label: str) -> URL:
    if isinstance(database_url, URL):
        return database_url

    try:
        return make_url(database_url)
    except (ArgumentError, ValueError) as exc:
        raise UnsafeTestDatabaseError(f"{label} URL is malformed.") from exc


def database_name_from_url(database_url: str | URL) -> str:
    parsed = _parse_database_url(database_url, label="Database")
    if not parsed.database:
        raise UnsafeTestDatabaseError("Database URL must include a database name.")
    return parsed.database


def database_identity_from_url(database_url: str | URL) -> tuple[str | None, int, str]:
    parsed = _parse_database_url(database_url, label="Database")
    database_name = database_name_from_url(parsed)
    host = (parsed.host or "").strip().lower() or None
    return host, parsed.port or 5432, database_name.lower()


def validate_database_identifier(database_name: str, *, label: str) -> str:
    if not database_name or not _DATABASE_NAME_PATTERN.fullmatch(database_name):
        raise UnsafeTestDatabaseError(
            f"{label} {database_name!r} must be a simple PostgreSQL identifier."
        )
    return database_name


def validate_test_database_url(
    test_database_url: str | None,
    primary_database_url: str,
    engine_database_url: str | URL | None = None,
) -> URL:
    if not test_database_url:
        raise UnsafeTestDatabaseError(
            "TEST_DATABASE_URL is required for database-backed tests."
        )

    test_url = _parse_database_url(
        normalize_async_database_url(test_database_url),
        label="TEST_DATABASE_URL",
    )
    test_name = database_name_from_url(test_url)
    normalized_test_name = test_name.lower()

    if not _DATABASE_NAME_PATTERN.fullmatch(test_name):
        raise UnsafeTestDatabaseError(
            f"Test database name {test_name!r} must be a simple PostgreSQL identifier."
        )

    if (
        normalized_test_name in _SYSTEM_DATABASES
        or not normalized_test_name.endswith(TEST_DATABASE_SUFFIX)
    ):
        raise UnsafeTestDatabaseError(
            f"Test database name {test_name!r} must end with "
            f"{TEST_DATABASE_SUFFIX!r} and must not be a PostgreSQL system database."
        )

    primary_url = _parse_database_url(
        normalize_async_database_url(primary_database_url),
        label="DATABASE_URL",
    )
    primary_name = database_name_from_url(primary_url)
    if normalized_test_name == primary_name.lower():
        raise UnsafeTestDatabaseError(
            "TEST_DATABASE_URL must not target the primary application database."
        )

    if engine_database_url is not None:
        if database_identity_from_url(engine_database_url) != database_identity_from_url(
            test_url
        ):
            raise UnsafeTestDatabaseError(
                "The test engine is not connected to TEST_DATABASE_URL."
            )

    return test_url
