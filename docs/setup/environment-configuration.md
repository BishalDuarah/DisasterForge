# Environment Configuration Guide

This guide documents the environment variables used by the current DisasterForge implementation. It is based on `services/disasterforge-api/app/core/config.py`, `.env.example`, and `apps/disasterforge-web/src/services/api.ts`.

## Root `.env` loading behavior

The backend loads a canonical environment file from the repository root:

- `services/disasterforge-api/app/core/config.py` resolves `REPOSITORY_ROOT/.env` (repo root) and passes it to Pydantic Settings.
- This means backend config is deterministic relative to repo layout, not the current working directory.

The real `.env` file may contain local secrets and must never be committed. Use `.env.example` as the template.

## Backend variables (root `.env`)

| Variable | Purpose | Safe example / default behavior |
|---|---|---|
| `APP_ENV` | Runtime environment label | `development` |
| `APP_VERSION` | API version string | `0.1.0` |
| `DATABASE_HOST` | PostgreSQL host | `db` (Docker) or `localhost` (local PostgreSQL) |
| `DATABASE_PORT` | PostgreSQL port | `5432` |
| `DATABASE_NAME` | Primary app database name | `disasterforge` |
| `DATABASE_USER` | DB username | `postgres` |
| `DATABASE_PASSWORD` | DB password (development only placeholder in template) | replace locally; do not commit real value |
| `DATABASE_URL` | Full async SQLAlchemy URL | `postgresql+asyncpg://<user>:<password>@<host>:5432/<db>` |
| `TEST_DATABASE_URL` | Dedicated test DB URL (DB-backed tests only) | must point to a DB name ending in `_test` and different from primary |
| `CORS_ORIGINS` | Comma-separated allowed frontend origins | `http://localhost:5173,http://127.0.0.1:5173` |
| `JWT_SECRET_KEY` | JWT signing key (development only placeholder in template) | generate locally for real use; never commit |
| `JWT_ALGORITHM` | JWT algorithm | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token lifetime (minutes) | `60` |
| `LLM_PROVIDER` | AI provider selector (`gemini` or `mock`) | `gemini` or `mock` |
| `LLM_MODEL` | Model name for provider | `gemini-2.5-pro` (default in config) |
| `LLM_API_KEY` | Provider API key | empty in template; set locally only when needed |
| `WORKSPACE_ROOT` | Application generation workspace root | `generation_workspaces` |
| `ARTIFACT_CONTENT_MAX_BYTES` | Max bytes read for artifact content inspection | `262144` |

## Frontend variable (`apps/disasterforge-web/.env`)

| Variable | Purpose | Safe example |
|---|---|---|
| `VITE_API_URL` | Base URL used by frontend API client (`src/services/api.ts`) | `http://localhost:8000` |

Only `VITE_*` variables should be exposed to the frontend. Do not place backend secrets or LLM API keys in frontend env files.

## Local PostgreSQL vs Docker host settings

Use one consistent configuration set:

### Docker Compose (DB service name `db`)
- `DATABASE_HOST=db`
- `DATABASE_URL=postgresql+asyncpg://postgres:<password>@db:5432/disasterforge`

### Local PostgreSQL on host machine
- `DATABASE_HOST=localhost`
- `DATABASE_URL=postgresql+asyncpg://postgres:<password>@localhost:5432/disasterforge`

`TEST_DATABASE_URL` should match the same host/credentials pattern but use a dedicated `_test` database name.

## Database URL consistency rules

- `DATABASE_URL` and the component DB fields should refer to the same intended primary database.
- `TEST_DATABASE_URL` must be different from the primary DB and end with `_test` (enforced by test safety checks).
- The backend normalizes PostgreSQL URLs to async SQLAlchemy format (`postgresql+asyncpg://`) when needed.

## Secret handling

- Never commit real `.env` files.
- Never copy real credentials into `.env.example` files.
- Rotate/revoke any exposed keys through the proper operational process (outside this documentation phase).
- Do not commit database backups or generated workspace artifacts.
- Treat JWT secrets and DB passwords as sensitive even in development.

## Docker note

The provided `docker-compose.yml` currently forwards core app/DB/CORS variables but does not forward LLM/workspace settings. If using Docker for AI-generation workflows, verify runtime configuration carefully and document any required compose changes as a separate, approved change.
