# Testing and Validation Guide

This guide documents the testing infrastructure present in the repository. No tests were executed during this documentation phase.

## Safety warning (read first)

Database-backed backend tests can truncate target tables and are designed to run only against a dedicated, safe test database.

- Do **not** point `TEST_DATABASE_URL` at the primary development database.
- `TEST_DATABASE_URL` must end with `_test` and differ from `DATABASE_URL`.
- The test harness validates DB safety (`tests/conftest.py`, `app/db/test_safety.py`) before DB-backed tests run.
- Hermetic tests (`@pytest.mark.hermetic`) do not require DB access.

## Backend tests (pytest)

**Location:** `services/disasterforge-api/tests` (58 `test_*.py` files present)

**Config:** `services/disasterforge-api/pytest.ini`
- `testpaths = tests`
- marker: `hermetic` (test does not access the database)

### 1. Hermetic/backend-safe tests (no DB required by marker)

Run from `services/disasterforge-api`:

```powershell
.\.venv\Scripts\python.exe -m pytest -m hermetic
```

This selects tests explicitly marked `hermetic`.

### 2. Database-backed tests (dedicated test DB required)

Prerequisites:
- PostgreSQL running
- Root `.env` (or environment) configured with safe `DATABASE_URL` and `TEST_DATABASE_URL`
- Dedicated test DB prepared/migrated

Prepare/migrate the test database (from `services/disasterforge-api`):

```powershell
$env:TEST_DATABASE_URL="postgresql+asyncpg://postgres:password@localhost:5432/disasterforge_test"
.\.venv\Scripts\python.exe scripts\prepare_test_database.py
```

Run all backend tests (from `services/disasterforge-api`):

```powershell
$env:TEST_DATABASE_URL="postgresql+asyncpg://postgres:password@localhost:5432/disasterforge_test"
.\.venv\Scripts\python.exe -m pytest
```

Notes:
- `prepare_test_database.py` creates the test DB if missing and applies Alembic migrations.
- It validates safety before creating/migrating and never drops/truncates/recreates the primary DB.
- `--maintenance-database` defaults to `postgres` and must not target the primary application DB.

### Known issue (documentation only)

Some environments may encounter test-preparation/migration issues depending on local DB state or configuration drift. Document and investigate failures before changing migrations or test safety logic; no fixes were applied in this documentation phase.

## Frontend tests and checks

**Location:** `apps/disasterforge-web`

Available scripts (`package.json`):
- `npm run test` — Vitest run (`vitest run`)
- `npm run lint` — oxlint
- `npm run build` — TypeScript build + Vite production build (`tsc -b && vite build`)
- `npm run dev` — local dev server

Run from `apps/disasterforge-web`:

```powershell
npm run lint
npm run test
npm run build
```

## What was/was not verified

- **Verified in this phase:** test/config/scripts exist and commands were derived from source (`pytest.ini`, `conftest.py`, `prepare_test_database.py`, `package.json`).
- **Not verified in this phase:** no backend/frontend tests, lint, build, or runtime checks were executed.
- **Historical regression result:** A prior comprehensive backend regression result (1,642 passed / 0 failed / 1 skipped) was referenced in project context, but no supporting execution-evidence artifact was found in the repository during this documentation phase. The figure is therefore omitted as verified repository evidence.
- Subsequent requirement-regeneration integrity enhancements are code-present and awaiting controlled runtime verification.

## Reporting guidance

When recording future test runs, capture:
- command used
- working directory
- environment (Python/Node/DB)
- pass/fail/skip counts
- whether DB-backed or hermetic scope was used
- any safety guards or setup issues encountered
