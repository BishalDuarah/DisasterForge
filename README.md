# DisasterForge

**AI-Assisted Collaborative Software Engineering Platform for Rapid Disaster-Response Application Development**

![Status](https://img.shields.io/badge/status-research%20prototype-1f6feb)
![Backend](https://img.shields.io/badge/backend-FastAPI-009688)
![Frontend](https://img.shields.io/badge/frontend-React%20%2B%20TypeScript-3178c6)
![Database](https://img.shields.io/badge/database-PostgreSQL-336791)
![AI](https://img.shields.io/badge/AI-Gemini%20%7C%20Mock%20Provider-6f42c1)

DisasterForge is an AI-assisted collaborative software engineering platform designed to transform high-level project ideas into structured requirements, reviewed system architectures, actionable development plans, and initial application scaffolding.

Built with a focus on rapid disaster-response application development, DisasterForge integrates structured AI generation, engineering artifact traceability, role-based collaboration, and human-in-the-loop validation within a unified platform. The project originated as a collaborative academic research initiative.

> **Project status:** Research prototype with implemented core platform capabilities. Some enhancements are code-present but awaiting controlled runtime verification; application generation currently produces initial engineering artifacts/scaffolds, not production-ready systems.

---

## Table of Contents

- [Project Overview](#project-overview)
- [Problem Statement](#problem-statement)
- [Key Features](#key-features)
- [Engineering Workflow](#engineering-workflow)
- [System Architecture](#system-architecture)
- [Technology Stack](#technology-stack)
- [Application Screenshots](#application-screenshots)
- [Repository Structure](#repository-structure)
- [Getting Started](#getting-started)
- [AI Configuration](#ai-configuration)
- [Testing and Validation](#testing-and-validation)
- [Current Implementation Status](#current-implementation-status)
- [DisasterForge vs. FloodShield](#disasterforge-vs-floodshield)
- [Research Direction](#research-direction)
- [Development Roadmap](#development-roadmap)
- [Project Team and Acknowledgements](#project-team-and-acknowledgements)
- [License](#license)

## Project Overview

DisasterForge provides a project workspace where teams can move from a high-level disaster-response problem statement to structured engineering artifacts with AI assistance and explicit human review points. The platform is organized around organizations and projects, with role-based collaboration and persisted engineering records.

### Core approach

- **AI-assisted:** Specialized AI agents generate structured requirements, architecture proposals/refinements, plans, and application-generation specifications.
- **Collaborative:** Organization/project membership and role checks support multi-user workflows.
- **Human-in-the-loop:** Generated artifacts can be reviewed, refined, approved, or rejected before downstream use.
- **Traceability-oriented:** Requirements, architecture elements, plan tasks, and generated application artifacts carry linkage metadata in the implemented data model and APIs.

## Problem Statement

Disaster-response software projects face high uncertainty and time pressure. Teams must translate incomplete domain input into testable requirements, coherent system architecture, actionable work breakdowns, and an initial implementation baseline. Manual handling of these activities can be slow and error-prone, especially when traceability between requirements, design, and implementation tasks is weak.

DisasterForge explores whether a structured AI-assisted workflow can support these early engineering stages while preserving human control over technical decisions. This repository documents the implemented platform and research direction; it does not claim experimentally verified productivity or accuracy improvements unless supported by published evaluation evidence.

## Key Features

- **Authentication and RBAC:** User registration/login/current-user flows, JWT-based auth, and organization/project membership role guards.
- **Organization and project management:** Organization/project lifecycle operations, member management, and project archive/status handling.
- **Requirements engineering:** AI-assisted requirement analysis, persisted generation records, requirement CRUD/review, and actors/use-cases/user-stories metadata.
- **Architecture workspace:** AI-assisted architecture generation/refinement, versioned architecture records, component updates, review decisions, and coverage inspection.
- **Project planning:** AI-assisted plan generation, versioned plan retrieval, review/approval/rejection transitions, and milestone/epic/task/dependency records.
- **Application scaffolding:** Generation of initial application structures/artifacts from an approved source plan, with persisted generation records and artifact inspection.
- **Traceability:** Linkage across requirements, architecture elements, plan tasks, and generated artifacts.
- **AI provider integration:** Config-driven Gemini and Mock provider support.
- **Public landing page:** Frontend landing route and workspace entry flow.
- **Automated testing infrastructure:** Backend pytest suites (including hermetic DB-safety checks) and frontend Vitest/oxlint/TypeScript build scripts.

## Engineering Workflow

```mermaid
flowchart TD
    A[Project definition<br/>Organization + project + team roles] --> B[Requirements engineering]
    B --> B1[AI-assisted analysis/generation]
    B1 --> B2[Requirement records<br/>actors, use cases, user stories]
    B2 --> B3{Human review}
    B3 -->|Edit / reject| B2
    B3 -->|Approve| C[Architecture generation]
    C --> C1[AI-assisted architecture proposal/refinement]
    C1 --> C2[Components, entities, APIs, decisions]
    C2 --> C3{Human review}
    C3 -->|Refine / reject| C1
    C3 -->|Approve| D[Project planning]
    D --> D1[AI-assisted plan generation]
    D1 --> D2[Milestones, epics, tasks, dependencies]
    D2 --> D3{Human review}
    D3 -->|Reject| D1
    D3 -->|Approve plan| E[Application scaffolding]
    E --> E1[Generation request validation<br/>requires approved source plan + active template/profile]
    E1 --> E2[Scaffolding + persisted artifacts]
    E2 --> E3[Artifact inspection / evaluation metadata]

    B2 -. traceability .-> C2
    C2 -. traceability .-> D2
    D2 -. approved source plan .-> E1
```

The diagram reflects implemented API-level workflow stages. Application generation eligibility is validated in the generation service: the source project plan must exist in the same project and be `APPROVED`, and the selected template/technology profile must be `ACTIVE`.

## System Architecture

```mermaid
flowchart LR
    U[Users / Project Team] --> FE[React + TypeScript Web UI<br/>Landing + workspaces]
    FE -->|REST / JSON| API[FastAPI Application Layer<br/>Auth, RBAC, project APIs]

    subgraph Backend[DisasterForge Backend - logical modules]
      API --> REQ[Requirements module]
      API --> ARCH[Architecture module]
      API --> PLAN[Planning module]
      API --> APPGEN[Application generation / scaffolding module]
      API --> CORE[Config, security, DB session, validation]
      REQ --> ORCH[AI orchestration/services]
      ARCH --> ORCH
      PLAN --> ORCH
      APPGEN --> ORCH
    end

    ORCH --> AIL[AI Intelligence Layer<br/>agents + provider adapters]
    AIL --> GEM[Gemini Provider]
    AIL --> MOCK[Mock Provider]

    REQ --> ORM[SQLAlchemy ORM / repositories]
    ARCH --> ORM
    PLAN --> ORM
    APPGEN --> ORM
    CORE --> ORM
    ORM --> DB[(PostgreSQL)]

    APPGEN --> WS[Generated workspace artifacts<br/>local workspace root]
```

This is a logical architecture view. The repository is organized as a monorepo with backend/frontend/AI-engine components; it does not represent independently deployed microservices.

## Technology Stack

Versions below are based on repository manifests/configuration inspected during documentation preparation.

| Layer | Technology | Evidence / notes |
|---|---|---|
| Frontend | React 19.2.8, React DOM 19.2.8, TypeScript ~6.0.2, Vite 8.2.0, React Router 7.18.2 | `apps/disasterforge-web/package.json` |
| Frontend UI/tooling | Tailwind CSS 4.0.0, Lucide React, Vitest 3.2.7, Testing Library, oxlint 1.75.0, jsdom | `apps/disasterforge-web/package.json` |
| Backend | FastAPI (>=0.100.0), Pydantic Settings (>=2.0.0), SQLAlchemy 2.x async, asyncpg, Alembic, PyJWT, Argon2, pytest/httpx | `services/disasterforge-api/requirements.txt` |
| Backend runtime (container) | Python 3.11-slim image | `services/disasterforge-api/Dockerfile` |
| Database | PostgreSQL 15 (Docker Compose image) | `docker-compose.yml` |
| AI integration | Gemini provider adapter (HTTP API) + deterministic Mock provider | `services/ai-engine/ai_engine/providers/` |
| Infrastructure | Docker Compose (dev stack: PostgreSQL + API) | `docker-compose.yml` |

**Version note:** Python/Node minimum supported versions are not formally pinned by repository policy. Use the Dockerfile/manifest versions as the safest reference; the frontend `package.json` does not declare an `engines` field.

## Application Screenshots

Application screenshots and workflow demonstrations will be added following publication review.

## Repository Structure

```text
DisasterForge/
├── apps/
│   ├── disasterforge-web/        # React + TypeScript frontend (landing + workspaces)
│   └── floodshield-web/          # Placeholder (README only)
├── services/
│   ├── disasterforge-api/        # FastAPI backend, Alembic migrations, tests, scripts
│   ├── ai-engine/                # AI agent/provider code used by backend
│   └── floodshield-api/          # Placeholder (README only)
├── ml/
│   └── flood-prediction/         # Placeholder (README only)
├── packages/
│   ├── shared-types/             # Placeholder package
│   ├── ui/                       # Placeholder package
│   └── config/                   # Placeholder package
├── docs/
│   ├── adr/                      # Architecture decision records
│   ├── architecture/             # Architecture documentation
│   ├── requirements/             # Requirements/project overview docs
│   ├── research/                 # Research notes and phase reports (internal; publication review required)
│   └── setup/                    # Local setup, environment, and testing guides
├── docker-compose.yml            # Dev Docker stack (PostgreSQL + API)
├── .env.example                  # Root environment template (safe placeholders)
└── README.md
```

Generated/local directories such as virtual environments, `node_modules`, build outputs, backups, and generation workspaces may exist locally but are not intended for publication.

## Getting Started

For full setup instructions, see [docs/setup/local-development.md](docs/setup/local-development.md).

### Prerequisites (verified references)

- Docker + Docker Compose (for the provided dev stack)
- Python compatible with backend dependencies (Docker image uses Python 3.11)
- Node.js + npm compatible with the frontend toolchain (`package.json` declares no `engines` field; use a version compatible with the Vite/React/TypeScript toolchain)
- PostgreSQL 15 when using the provided Docker Compose database image (local PostgreSQL installations should be compatible with the project configuration)

### Quick start (Windows PowerShell)

This quick start uses the recommended hybrid mode: Docker PostgreSQL + locally running backend/frontend.

1. Create environment files only if they do not already exist:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path apps/disasterforge-web/.env)) { Copy-Item apps/disasterforge-web/.env.example apps/disasterforge-web/.env }
```

2. Configure root `.env` before starting services. For Docker PostgreSQL with a locally running backend, set:

```env
DATABASE_HOST=localhost
DATABASE_URL=postgresql+asyncpg://postgres:postgres_dev_password_change_me@localhost:5432/disasterforge
TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres_dev_password_change_me@localhost:5432/disasterforge_test
JWT_SECRET_KEY=<set-a-local-development-secret>
LLM_PROVIDER=mock
LLM_MODEL=gemini-2.5-pro
LLM_API_KEY=
```

Use `LLM_PROVIDER=mock` for initial local exploration (supported by the backend provider selector). Set `LLM_PROVIDER=gemini` only when you have a valid `LLM_API_KEY`; Gemini generation requires a valid API key.

3. Start PostgreSQL (Docker, from repository root):

```powershell
docker compose up -d db
```

4. Create backend virtual environment and install dependencies (from `services/disasterforge-api`):

```powershell
cd services/disasterforge-api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

5. Apply migrations against the intended development database (from `services/disasterforge-api`):

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

6. Run backend API (from `services/disasterforge-api`):

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

7. Run frontend (new terminal, from `apps/disasterforge-web`):

```powershell
npm ci
npm run dev
```

Use `npm install` only when you intentionally need to update/install outside a clean lockfile-based install.

### Local URLs

- Frontend: `http://localhost:5173`
- Backend API root: `http://localhost:8000/`
- API health: `http://localhost:8000/api/v1/health`
- API readiness: `http://localhost:8000/api/v1/health/ready`

## AI Configuration

See [docs/setup/environment-configuration.md](docs/setup/environment-configuration.md) for full variable details.

- **Supported provider identifiers (code-present):** `gemini`, `mock` (`LLM_PROVIDER`).
- **Gemini:** uses `LLM_API_KEY` and `LLM_MODEL` (default in config: `gemini-2.5-pro`). Requests are sent through the Gemini provider adapter; a valid key and network access are required.
- **Mock provider:** deterministic provider for local/testing-oriented flows; selected by `LLM_PROVIDER=mock`.
- **Important:** Mock provider is not an automatic production fallback. Provider selection is configuration-driven.
- **Security:** keep `LLM_API_KEY` empty in templates, never commit real keys, and never place provider secrets in frontend `VITE_*` variables.

## Testing and Validation

See [docs/setup/testing-guide.md](docs/setup/testing-guide.md) for commands and safety rules.

- **Backend:** pytest suite in `services/disasterforge-api/tests` (58 test files present), including `hermetic` tests that do not require DB access.
- **DB-backed backend tests:** require a dedicated `TEST_DATABASE_URL` pointing to a safe `_test` database; the test harness enforces safety checks.
- **Frontend:** Vitest (`npm run test`), oxlint (`npm run lint`), TypeScript/Vite build (`npm run build`).
- **Verification status:** No tests were executed during this documentation phase. Requirement-regeneration integrity enhancements are code-present and awaiting controlled runtime verification.

## Current Implementation Status

| Area | Status | Notes |
|---|---|---|
| Authentication and RBAC | Implemented (code-present) | JWT auth + org/project membership role guards. |
| Organization/project management | Implemented (code-present) | CRUD/member/archive flows exposed by API routes. |
| Requirements engineering | Implemented (code-present) | AI analysis + persisted generations + review/approval/metadata endpoints. |
| Architecture generation/refinement/versioning | Implemented (code-present) | Analyze/refine/history/approve/reject/coverage endpoints. |
| Project planning and WBS | Implemented (code-present) | Plan generation, versioned retrieval, status transitions, WBS entities. |
| Application scaffolding | Implemented (initial / code-present) | Generates initial structured artifacts and workspace outputs; requires an approved source plan and active template/profile. |
| Gemini/Mock provider integration | Implemented (code-present) | Config-driven provider selection. |
| Landing page and workspaces UI | Implemented (code-present) | Frontend routes/components and tests present. |
| Automated testing infrastructure | Implemented (code-present) | Backend/frontend test and lint tooling configured. |
| Requirement regeneration integrity enhancements | Implemented (code-present), verification pending | Code/docs present; controlled runtime verification pending. |
| FloodShield proof of concept | Planned / placeholder | Placeholder directories/readmes only. |
| Advanced generation / comparative evaluation | Planned | Research and roadmap items; not claimed as complete. |

## DisasterForge vs. FloodShield

- **DisasterForge** is the reusable AI-assisted software engineering platform implemented in this repository.
- **FloodShield** is the planned disaster-response proof-of-concept application intended to be developed using DisasterForge workflows.

Current repository state: FloodShield web/API/ML directories exist as placeholders (README files only). No FloodShield application implementation is claimed.

## Research Direction

The project follows an academic research direction around AI-assisted software engineering for disaster-response domains. Existing research questions (from `docs/research/research-direction.md`) include:

- Can AI-assisted requirement analysis reduce software development planning time?
- Can AI-assisted project scaffolding reduce initial development effort?
- How complete and accurate are AI-generated software engineering artifacts?
- Can disaster-specific templates improve rapid application development?

These are research questions and proposed evaluation directions, not measured experimental results. Comparative evaluation is planned.

## Development Roadmap

- [ ] Controlled runtime verification for requirement regeneration integrity enhancements.
- [ ] Evidence-grounded AI engineering improvements and evaluation instrumentation.
- [ ] Architecture evaluation and version-selection improvements.
- [ ] Advanced application generation beyond initial scaffolding.
- [ ] FloodShield proof-of-concept implementation.
- [ ] Comparative experimental evaluation and published results.

No completion dates are implied.

## Project Team and Acknowledgements

DisasterForge is a collaborative academic research project. Contributor names, supervisor acknowledgements, and institutional attributions are deferred until publication approval. No private contact details are published in this repository.

## License

No license has been selected or approved for publication at this time. Until a license is explicitly added, this repository should not be represented as open-source software.
