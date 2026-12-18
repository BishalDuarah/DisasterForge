# Local Development Guide

This guide describes a reproducible local setup path for the current DisasterForge repository state. It is based on inspected configuration/manifests; commands were not executed during documentation preparation.

## Prerequisites

| Tool | Verified reference | Notes |
|---|---|---|
| Docker + Docker Compose | `docker-compose.yml` | Used for PostgreSQL and optional API container dev stack. |
| Python | `services/disasterforge-api/Dockerfile` uses `python:3.11-slim` | Use a Python 3.11-compatible environment for best alignment. |
| Node.js + npm | `apps/disasterforge-web/package.json` + `package-lock.json` present | `package.json` does not declare `engines`; use a Node/npm version compatible with the Vite 8 / React 19 / TypeScript toolchain. |
| PostgreSQL | `docker-compose.yml` uses `postgres:15-alpine` | PostgreSQL 15 is the verified Docker image version. Local PostgreSQL outside Docker should be compatible with the project configuration. |

## Repository paths

- Backend: `services/disasterforge-api`
- Frontend: `apps/disasterforge-web`
- AI engine code (used by backend): `services/ai-engine`
- Root env template: `.env.example`
- Frontend env template: `apps/disasterforge-web/.env.example`

## 1. Environment setup

From repository root (`E:\DisasterForge`), create env files only when missing:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path apps/disasterforge-web/.env)) { Copy-Item apps/disasterforge-web/.env.example apps/disasterforge-web/.env }
```

Configure root `.env` before starting backend services. At minimum review:

- `DATABASE_HOST`
- `DATABASE_URL`
- `TEST_DATABASE_URL`
- `JWT_SECRET_KEY`
- `LLM_PROVIDER`
- `LLM_MODEL`
- `LLM_API_KEY`

Recommended for initial local exploration:

```env
LLM_PROVIDER=mock
LLM_MODEL=gemini-2.5-pro
LLM_API_KEY=
```

`mock` is supported by the backend provider selector. Gemini generation requires a valid `LLM_API_KEY` and network access.

### Database host/URL mapping

The `.env.example` defaults are Docker-oriented (`DATABASE_HOST=db`, DB URL uses `@db:5432`). Choose the matching mode:

**Hybrid mode (recommended quick start): Docker PostgreSQL + local backend**
- Start DB with Docker Compose (publishes `localhost:5432`).
- Set:
  - `DATABASE_HOST=localhost`
  - `DATABASE_URL=postgresql+asyncpg://postgres:postgres_dev_password_change_me@localhost:5432/disasterforge`
  - `TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres_dev_password_change_me@localhost:5432/disasterforge_test`

**Full Docker mode (API + DB in Docker Compose)**
- Keep `DATABASE_HOST=db` and DB URLs using `@db:5432/...`.

**Local PostgreSQL (no Docker)**
- Use `localhost` (or your local host) and a matching local PostgreSQL connection URL.

## 2. Start PostgreSQL

### Option A: Docker (recommended)

From repository root:

```powershell
docker compose up -d db
```

The compose file creates a PostgreSQL 15 container (`disasterforge_db`) with port `5432:5432`.

### Option B: Local PostgreSQL

Install a compatible local PostgreSQL version and create a database/user matching your `.env` values. Ensure `DATABASE_HOST`, `DATABASE_PORT`, `DATABASE_NAME`, `DATABASE_USER`, `DATABASE_PASSWORD`, and `DATABASE_URL` are consistent.

## 3. Backend setup

From `services/disasterforge-api`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Cross-platform alternative (activation):

```bash
# Linux/macOS
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Apply database migrations

Run Alembic from `services/disasterforge-api` (where `alembic.ini` exists) against the intended development database configured by root `.env`:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

If using an activated virtual environment:

```powershell
alembic upgrade head
```

**Known limitation (config-sensitive):** If the configured database URL contains percent-encoded characters (for example `%` sequences in passwords), Alembic/ConfigParser URL interpolation may fail. Use a password/URL form that avoids problematic percent-encoding for local development, or adjust configuration handling in a separate approved code change.

## 4. Run backend API

From `services/disasterforge-api`:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

API endpoints:
- `http://localhost:8000/` (service root)
- `http://localhost:8000/api/v1/health`
- `http://localhost:8000/api/v1/health/ready`
- `http://localhost:8000/docs` (OpenAPI UI)

## 5. Run frontend

From `apps/disasterforge-web`:

```powershell
npm ci
npm run dev
```

Use `npm install` only when intentionally updating dependencies or when a clean lockfile-based install is not appropriate.

Frontend URL: `http://localhost:5173`

The frontend reads `VITE_API_URL` and defaults to `http://localhost:8000` when unset (`src/services/api.ts`).

## 6. Docker dev stack (API + DB)

The repository includes a Docker Compose dev stack for PostgreSQL and the API.

From repository root:

```powershell
docker compose up --build -d
```

### Docker limitation (current config)

`docker-compose.yml` passes core DB/CORS/app env vars to `disasterforge-api`, but it does **not** currently forward LLM settings (`LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`) or workspace settings (`WORKSPACE_ROOT`, `ARTIFACT_CONTENT_MAX_BYTES`). AI generation features may be limited in Docker unless configuration is extended. This guide documents the limitation; Docker files were not modified.

Also note the compose API service does not run Alembic migrations automatically on startup.

## Troubleshooting

| Symptom | Likely cause | Check |
|---|---|---|
| API readiness fails (`/api/v1/health/ready`) | DB unavailable or wrong DB URL/host | Verify PostgreSQL is running; check `DATABASE_*`/`DATABASE_URL`; use `localhost` for local host, `db` inside Docker network. |
| CORS errors in browser | Frontend origin not allowed | Ensure `CORS_ORIGINS` includes `http://localhost:5173` (or your frontend URL). |
| LLM generation errors | Missing/invalid provider config | Set `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` (for Gemini) in root `.env`; use `mock` for deterministic local flows where supported. |
| Import/path issues for AI engine | Running outside repo layout | Run backend from `services/disasterforge-api` within the repo; `app.main` adds `services/ai-engine` to `sys.path` at runtime. |
| Alembic cannot connect | Wrong DB URL/host | Confirm root `.env` values and DB availability before `alembic upgrade head`. |
| Alembic URL interpolation error (`%`) | Percent-encoded password/URL interpreted by config parser | Use a local-dev password/URL without problematic percent-encoding, or handle in a separate approved code change. |
| Test DB safety error | `TEST_DATABASE_URL` missing/unsafe | See [Testing Guide](./testing-guide.md); use a dedicated DB name ending in `_test`. |
