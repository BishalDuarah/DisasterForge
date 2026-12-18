"""
Sprint 5.5E — Scaffolding Lifecycle + Artifact Persistence tests.

Covers the two entry points of ``ScaffoldingLifecycleService``:
  * ``scaffold_generation`` — persist artifacts of an existing GENERATED
    generation that already passed the Sprint 5.4C readiness gate.
  * ``generate`` — full pipeline: RUNNING → GENERATED with atomic persistence.

Also covers:
  - DB-level constraint tests (partial unique indexes, legacy duplicate
    path rejection).
  - Error scrubbing (secrets/tracebacks never reach persisted FAILED state).
  - Alembic single-head assertion updated to 7a3e5b91c2d4.

Out of scope: REST endpoints, agents, evaluation (Sprint 5.5F).
"""
from __future__ import annotations

import hashlib
import re
import uuid
from pathlib import Path
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import async_session_maker
from app.models.user import User
from app.models.organization import Organization
from app.models.project import Project
from app.models.architecture import (
    Architecture,
    ArchitectureComponent,
    ArchitectureApi,
    ArchitectureDataEntity,
)
from app.models.plan import ProjectPlan, ProjectTask
from app.models.requirement import Requirement
from app.models.template import ApplicationTemplate, TechnologyProfile
from app.models.application import Application, ApplicationModule, ApplicationArtifact
from app.models.application_generation import ApplicationGeneration
from app.repositories.application import ApplicationRepository
from app.repositories.application_generation import ApplicationGenerationRepository
from app.repositories.template import ApplicationTemplateRepository
from app.repositories.plan import PlanRepository
from app.services.application import ApplicationService
from app.services.application_generation import (
    ApplicationGenerationService,
    GenerationSpecificationInvalidError,
)
from app.services.scaffolding.engine import (
    ScaffoldingEngine,
    ScaffoldingPreflightError,
    StaticTextRenderer,
)
from app.services.scaffolding.filesystem import ExistingArtifactError
from app.services.scaffolding_lifecycle import (
    ScaffoldingLifecycleService,
    GenerationNotReadyError,
    GenerationSpecificationUnacceptableError,
    PersistedArtifactRecord,
    ScaffoldingLifecycleResult,
    scaffolding_lifecycle_service,
)


# =====================================================================
# Services
# =====================================================================

SERVICES = ["anyio"]


# =====================================================================
# Helpers — deterministic seed builders
# =====================================================================

def _user(suffix: str = "") -> User:
    return User(
        id=uuid.uuid4(),
        name=f"User{suffix}",
        email=f"user{suffix}@test.com",
        password_hash="hash",
        is_active=True,
    )


def _org(suffix: str = "") -> Organization:
    return Organization(id=uuid.uuid4(), name=f"Org{suffix}")


def _project(org_id: uuid.UUID, suffix: str = "") -> Project:
    return Project(
        id=uuid.uuid4(),
        name=f"Project{suffix}",
        description="desc",
        disaster_type="flood",
        organization_id=org_id,
    )


def _arch(
    project_id: uuid.UUID, user_id: uuid.UUID, version: int = 1
) -> Architecture:
    return Architecture(
        id=uuid.uuid4(),
        project_id=project_id,
        version=version,
        title="Arch",
        architecture_style="MODULAR_MONOLITH",
        description="Core arch",
        status="APPROVED",
        source="AI_GENERATED",
        created_by=user_id,
    )


def _comp(arch_id: uuid.UUID, code: str) -> ArchitectureComponent:
    return ArchitectureComponent(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        component_code=code,
        name=f"Component {code}",
        component_type="BACKEND",
        description=f"Component {code} description",
        responsibilities=[f"r-{code}"],
        technology="python",
        source="AI_GENERATED",
    )


def _api(arch_id: uuid.UUID, code: str) -> ArchitectureApi:
    return ArchitectureApi(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        api_code=code,
        name=f"API {code}",
        method="POST",
        path=f"/api/{code.lower()}",
        description=f"API {code} description",
        authentication_required=False,
        source="AI_GENERATED",
    )


def _entity(arch_id: uuid.UUID, code: str) -> ArchitectureDataEntity:
    return ArchitectureDataEntity(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        entity_code=code,
        name=f"Entity {code}",
        description=f"Entity {code} description",
        attributes={"id": "UUID"},
        source="AI_GENERATED",
    )


def _plan(
    project_id: uuid.UUID,
    arch_id: uuid.UUID,
    arch_version: int,
    user_id: uuid.UUID,
    version: int = 1,
    status: str = "APPROVED",
) -> ProjectPlan:
    return ProjectPlan(
        id=uuid.uuid4(),
        project_id=project_id,
        version=version,
        title=f"Plan v{version}",
        description="Plan desc",
        status=status,
        source="AI_GENERATED",
        source_architecture_id=arch_id,
        source_architecture_version=arch_version,
        created_by=user_id,
    )


def _task(
    plan_id: uuid.UUID, code: str, order_index: int = 1
) -> ProjectTask:
    return ProjectTask(
        id=uuid.uuid4(),
        plan_id=plan_id,
        task_code=code,
        title=f"Task {code}",
        description=f"Task {code} description",
        task_type="BACKEND",
        priority="HIGH",
        status="TODO",
        estimated_effort=4.0,
        effort_unit="HOURS",
        order_index=order_index,
        source="AI_GENERATED",
    )


def _template(
    code: str = "generic-backend-app",
    version: str = "1.0",
    status: str = "ACTIVE",
    configuration: Optional[Dict[str, Any]] = None,
) -> ApplicationTemplate:
    return ApplicationTemplate(
        id=uuid.uuid4(),
        code=code,
        name=f"Template {code}",
        version=version,
        description="Template desc",
        configuration=configuration or {},
        status=status,
    )


def _profile(
    code: str = "python-web-stack",
    version: str = "1.0",
    status: str = "ACTIVE",
    configuration: Optional[Dict[str, Any]] = None,
) -> TechnologyProfile:
    return TechnologyProfile(
        id=uuid.uuid4(),
        code=code,
        name=f"Profile {code}",
        version=version,
        description="Profile desc",
        configuration=configuration or {},
        status=status,
    )


def _req(
    project_id: uuid.UUID,
    code: str,
    status: str = "APPROVED",
    req_type: str = "FUNCTIONAL",
) -> Requirement:
    return Requirement(
        id=uuid.uuid4(),
        project_id=project_id,
        requirement_code=code,
        title=f"Requirement {code}",
        description=f"Requirement {code} description",
        requirement_type=req_type,
        priority="HIGH",
        source="HUMAN_CREATED",
        status=status,
    )


# ---------------------------------------------------------------------------
# Canonical spec aligned to the seeded context
# ---------------------------------------------------------------------------

def _canonical_spec(
    plan: ProjectPlan,
    template: ApplicationTemplate,
    profile: TechnologyProfile,
) -> Dict[str, Any]:
    return {
        "schema_version": "1.0",
        "application": {
            "name": "Sample Generic Application",
            "description": "A generic sample application for deterministic testing.",
            "code": "sample-generic-app",
            "version": "1.0",
        },
        "modules": [
            {
                "code": "core",
                "name": "Core Business Logic",
                "description": "Core requirement processing logic.",
                "module_type": "BACKEND",
                "traceability": {
                    "requirement_codes": ["FR-001", "FR-002"],
                    "architecture_component_codes": ["CMP-001"],
                    "architecture_api_codes": ["API-001", "API-002"],
                    "task_codes": ["TASK-001", "TASK-002"],
                },
            },
            {
                "code": "data",
                "name": "Data Persistence",
                "description": "Persistence layer.",
                "module_type": "SERVICE",
                "traceability": {
                    "requirement_codes": ["FR-003"],
                    "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
                    "task_codes": ["TASK-003"],
                },
            },
        ],
        "artifacts": [
            {
                "code": "app_entry",
                "path": "core/main.py",
                "artifact_type": "SOURCE",
                "description": "Application entry point.",
                "module_code": "core",
                "language": "python",
                "purpose": "Bootstraps the web application.",
                "traceability": {
                    "requirement_codes": ["FR-001"],
                    "architecture_component_codes": ["CMP-001"],
                    "architecture_api_codes": ["API-001"],
                    "task_codes": ["TASK-001"],
                },
            },
            {
                "code": "validation_service",
                "path": "core/services/validation.py",
                "artifact_type": "SOURCE",
                "description": "Business logic.",
                "module_code": "core",
                "language": "python",
                "purpose": "Validates requirements.",
                "traceability": {
                    "requirement_codes": ["FR-002"],
                    "architecture_component_codes": ["CMP-001"],
                    "architecture_api_codes": ["API-002"],
                    "task_codes": ["TASK-002"],
                },
            },
            {
                "code": "requirement_model",
                "path": "data/models/requirement.py",
                "artifact_type": "DATABASE",
                "description": "Data model.",
                "module_code": "data",
                "language": "python",
                "purpose": "Defines entity structure.",
                "traceability": {
                    "requirement_codes": ["FR-001", "FR-003"],
                    "architecture_data_entity_codes": ["ENT-001"],
                    "task_codes": ["TASK-003"],
                },
            },
            {
                "code": "validation_model",
                "path": "data/models/validation.py",
                "artifact_type": "DATABASE",
                "description": "Validation model.",
                "module_code": "data",
                "language": "python",
                "purpose": "Defines validation result entity.",
                "traceability": {
                    "requirement_codes": ["FR-002"],
                    "architecture_data_entity_codes": ["ENT-002"],
                    "task_codes": ["TASK-003"],
                },
            },
            {
                "code": "config_settings",
                "path": "core/config/settings.py",
                "artifact_type": "CONFIGURATION",
                "description": "Configuration settings.",
                "module_code": "core",
                "language": "python",
                "purpose": "Centralizes configuration.",
            },
            {
                "code": "app_tests",
                "path": "tests/test_core.py",
                "artifact_type": "TEST",
                "description": "Core tests.",
                "module_code": "core",
                "language": "python",
                "purpose": "Validates core behavior.",
            },
        ],
        "external_dependencies": [
            {
                "name": "fastapi",
                "version_constraint": ">=0.100.0",
                "ecosystem": "pypi",
            },
            {
                "name": "pydantic",
                "version_constraint": ">=2.0",
                "ecosystem": "pypi",
            },
            {
                "name": "sqlalchemy",
                "version_constraint": ">=2.0",
                "ecosystem": "pypi",
            },
        ],
        "traceability": {
            "requirement_codes": ["FR-001", "FR-002", "FR-003", "NFR-001"],
            "architecture_component_codes": ["CMP-001", "CMP-002"],
            "architecture_api_codes": ["API-001", "API-002"],
            "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
            "task_codes": ["TASK-001", "TASK-002", "TASK-003"],
        },
        "template_provenance": {
            "template_code": template.code,
            "template_version": template.version,
        },
        "technology_profile_provenance": {
            "technology_profile_code": profile.code,
            "technology_profile_version": profile.version,
        },
        "project_plan_provenance": {
            "project_plan_id": str(plan.id),
            "project_plan_version": str(plan.version),
            "task_codes": ["TASK-001", "TASK-002", "TASK-003"],
        },
    }


# ---------------------------------------------------------------------------
# Full context seed
# ---------------------------------------------------------------------------

async def _seed_full(session: AsyncSession, suffix: str = "") -> Dict[str, Any]:
    """Seed a complete, canonical generation context and commit.

    The template-profile association is created so that
    ``ApplicationService.associate_application_definition`` succeeds.
    """
    user = _user(suffix)
    org = _org(suffix)
    session.add(user)
    session.add(org)
    await session.flush()

    project = _project(org.id, suffix)
    session.add(project)
    await session.flush()

    reqs = []
    for code in ["FR-001", "FR-002", "FR-003", "NFR-001"]:
        r = _req(project.id, code)
        session.add(r)
        reqs.append(r)
    await session.flush()

    arch = _arch(project.id, user.id, version=1)
    session.add(arch)
    await session.flush()

    comps = []
    for code in ["CMP-001", "CMP-002"]:
        c = _comp(arch.id, code)
        session.add(c)
        comps.append(c)

    apis = []
    for code in ["API-001", "API-002"]:
        a = _api(arch.id, code)
        session.add(a)
        apis.append(a)

    ents = []
    for code in ["ENT-001", "ENT-002"]:
        e = _entity(arch.id, code)
        session.add(e)
        ents.append(e)
    await session.flush()

    plan = _plan(project.id, arch.id, arch.version, user.id, version=1)
    session.add(plan)
    await session.flush()

    tasks = []
    for i, code in enumerate(
        ["TASK-001", "TASK-002", "TASK-003"], start=1
    ):
        t = _task(plan.id, code, order_index=i)
        session.add(t)
        tasks.append(t)
    await session.flush()

    tpl_code = (
        f"generic-backend-app-{suffix}" if suffix else "generic-backend-app"
    )
    prof_code = (
        f"python-web-stack-{suffix}" if suffix else "python-web-stack"
    )
    tpl = _template(tpl_code, "1.0", "ACTIVE")
    prof = _profile(prof_code, "1.0", "ACTIVE")
    session.add(tpl)
    session.add(prof)
    await session.flush()

    template_repo = ApplicationTemplateRepository()
    await template_repo.associate_profile(session, tpl, prof)
    await session.flush()

    await session.commit()

    return dict(
        user=user,
        org=org,
        project=project,
        requirements=reqs,
        arch=arch,
        components=comps,
        apis=apis,
        entities=ents,
        plan=plan,
        tasks=tasks,
        template=tpl,
        profile=prof,
    )


async def _start_generation(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    plan: ProjectPlan,
    template: ApplicationTemplate,
    profile: TechnologyProfile,
    status: str = "RUNNING",
    spec: Optional[Dict[str, Any]] = None,
) -> ApplicationGeneration:
    """Create a generation via the service (RUNNING), optionally transition.

    When ``status`` is ``GENERATED``, ``complete_generation`` is called
    with the canonical spec.  When ``status`` is ``FAILED``, the generation
    is manually set to FAILED via the repository.
    """
    gen_service = ApplicationGenerationService()
    gen = await gen_service.start_generation(
        db,
        project_id=project_id,
        source_plan_id=plan.id,
        template_id=template.id,
        technology_profile_id=profile.id,
        agent_type="test",
        agent_version="0.0.1",
        prompt_version="1.0",
        provider="test",
        model="test-model",
        input_snapshot={
            "project": {"project_id": str(project_id)},
            "requirements": [],
            "architecture": {},
            "project_plan": {"plan_id": str(plan.id), "version": str(plan.version)},
            "template": {"code": template.code, "version": template.version},
            "technology_profile": {"code": profile.code, "version": profile.version},
        },
    )
    if status == "GENERATED":
        spec_dict = spec or _canonical_spec(plan, template, profile)
        gen = await gen_service.complete_generation(
            db,
            project_id=project_id,
            generation_id=gen.id,
            specification=spec_dict,
        )
    elif status == "FAILED":
        gen_repo = ApplicationGenerationRepository()
        gen = await gen_repo.update(
            db, gen, status="FAILED",
            error_code="TestError", error_message="test failure",
        )
        await db.commit()
    await db.refresh(gen)
    return gen


def _engine() -> ScaffoldingEngine:
    return ScaffoldingEngine(StaticTextRenderer())


async def _make_application(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    source_plan_id: uuid.UUID,
) -> Application:
    """Create a bare application (no association) for DB-level tests."""
    app_service = ApplicationService()
    app = await app_service.create_application(
        db,
        project_id=project_id,
        source_plan_id=source_plan_id,
        name="Bare Application",
        description="Application created for schema-level tests.",
    )
    return app


# =====================================================================
# 1. TestScaffoldGenerationReady
# =====================================================================

@pytest.mark.anyio
class TestScaffoldGenerationReady:
    """Tests for ``scaffold_generation`` on an existing GENERATED generation."""

    @pytest.fixture(autouse=True)
    async def _db_session(self, anyio_backend):
        async with async_session_maker() as session:
            self.db = session
            yield

    @pytest.fixture(autouse=True)
    async def _seed(self, anyio_backend):
        self.ctx = await _seed_full(self.db)
        self.project_id = self.ctx["project"].id

    async def test_persists_generated_artifacts_metadata(self, anyio_backend, tmp_path):
        gen = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="GENERATED",
        )
        svc = ScaffoldingLifecycleService()
        result = await svc.scaffold_generation(
            self.db,
            project_id=self.project_id,
            generation_id=gen.id,
            workspace_root=tmp_path / "ws",
            engine=_engine(),
        )

        assert result.generation_status == "GENERATED"
        assert result.generation_id == str(gen.id)

        app_repo = ApplicationRepository()
        application = await app_repo.get_by_source_plan(
            self.db, self.project_id, gen.source_plan_id
        )
        assert application is not None
        assert result.application_id == str(application.id)

        modules = await app_repo.list_modules_by_application(
            self.db, application.id
        )
        module_codes = [m.module_code for m in modules]
        assert sorted(module_codes) == ["core", "data"]

        spec = _canonical_spec(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        expected_artifact_paths = {a["path"] for a in spec["artifacts"]}
        persisted_artifact_paths = {r.path for r in result.artifacts}
        assert expected_artifact_paths == persisted_artifact_paths

        task_repo = PlanRepository()
        tasks = await task_repo.list_tasks_by_plan(self.db, gen.source_plan_id)
        task_id_by_code = {t.task_code: t.id for t in tasks}

        db_artifacts = await app_repo.list_artifacts_by_application(
            self.db, application.id
        )
        assert len(db_artifacts) == len(expected_artifact_paths)

        spec_by_path = {a["path"]: a for a in spec["artifacts"]}
        for art in db_artifacts:
            assert art.generation_id == gen.id
            assert art.status == "GENERATED"
            spec_art = spec_by_path.get(art.artifact_path)
            if spec_art is not None:
                assert art.artifact_type == spec_art["artifact_type"]
                expected_sha = hashlib.sha256(
                    spec_art["code"].encode("utf-8")
                ).hexdigest()
                assert art.sha256 == expected_sha
                assert art.size == len(spec_art["code"].encode("utf-8"))

        for rec in result.artifacts:
            file_path = tmp_path / "ws" / rec.path
            assert file_path.exists()
            content = file_path.read_bytes()
            assert len(content) == rec.size
            assert hashlib.sha256(content).hexdigest() == rec.sha256

    async def test_generation_status_unmoved(self, anyio_backend, tmp_path):
        gen = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="GENERATED",
        )
        svc = ScaffoldingLifecycleService()
        await svc.scaffold_generation(
            self.db,
            project_id=self.project_id,
            generation_id=gen.id,
            workspace_root=tmp_path / "ws",
            engine=_engine(),
        )

        await self.db.refresh(gen)
        assert gen.status == "GENERATED"

    async def test_artifacts_are_project_generation_scoped(
        self, anyio_backend, tmp_path
    ):
        gen = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="GENERATED",
        )
        svc = ScaffoldingLifecycleService()
        await svc.scaffold_generation(
            self.db,
            project_id=self.project_id,
            generation_id=gen.id,
            workspace_root=tmp_path / "ws",
            engine=_engine(),
        )

        app_repo = ApplicationRepository()
        artifacts = await app_repo.list_artifacts_by_generation(
            self.db, self.project_id, gen.id
        )
        assert len(artifacts) == 6

        foreign_project_id = uuid.uuid4()
        foreign_artifacts = await app_repo.list_artifacts_by_generation(
            self.db, foreign_project_id, gen.id
        )
        assert foreign_artifacts == []

    async def test_legacy_and_generated_share_path_ok(self, anyio_backend):
        gen = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="GENERATED",
        )

        app_repo = ApplicationRepository()
        application = await _make_application(
            self.db,
            project_id=self.project_id,
            source_plan_id=gen.source_plan_id,
        )

        app_service = ApplicationService()
        legacy = await app_service.create_artifact(
            self.db,
            project_id=self.project_id,
            application_id=application.id,
            artifact_path="shared/legacy.py",
        )
        assert legacy.generation_id is None

        generated = await app_repo.create_artifact(
            self.db,
            application_id=application.id,
            generation_id=gen.id,
            artifact_path="shared/legacy.py",
            status="GENERATED",
            size=100,
            sha256="a" * 64,
        )
        assert generated.generation_id == gen.id

        all_arts = await app_repo.list_artifacts_by_application(
            self.db, application.id
        )
        paths = [a.artifact_path for a in all_arts]
        assert paths.count("shared/legacy.py") == 2

    async def test_duplicate_path_within_generation_rejected(
        self, anyio_backend
    ):
        gen = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="GENERATED",
        )
        app_repo = ApplicationRepository()
        app = await _make_application(
            self.db,
            project_id=self.project_id,
            source_plan_id=gen.source_plan_id,
        )

        await app_repo.create_artifact(
            self.db,
            application_id=app.id,
            generation_id=gen.id,
            artifact_path="x/dup.py",
            status="GENERATED",
            size=10,
            sha256="b" * 64,
        )

        with pytest.raises(IntegrityError):
            await app_repo.create_artifact(
                self.db,
                application_id=app.id,
                generation_id=gen.id,
                artifact_path="x/dup.py",
                status="GENERATED",
                size=20,
                sha256="c" * 64,
            )
            await self.db.flush()

    async def test_not_ready_running_refused(self, anyio_backend, tmp_path):
        gen = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="RUNNING",
        )
        svc = ScaffoldingLifecycleService()
        with pytest.raises(GenerationNotReadyError):
            await svc.scaffold_generation(
                self.db,
                project_id=self.project_id,
                generation_id=gen.id,
                workspace_root=tmp_path / "ws",
                engine=_engine(),
            )
        assert not (tmp_path / "ws").exists()

    async def test_not_ready_failed_refused(self, anyio_backend, tmp_path):
        gen = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="FAILED",
        )
        svc = ScaffoldingLifecycleService()
        with pytest.raises(GenerationNotReadyError):
            await svc.scaffold_generation(
                self.db,
                project_id=self.project_id,
                generation_id=gen.id,
                workspace_root=tmp_path / "ws",
                engine=_engine(),
            )

    async def test_not_ready_invalid_spec_refused(
        self, anyio_backend, tmp_path
    ):
        gen = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="GENERATED",
        )
        gen_repo = ApplicationGenerationRepository()
        gen.specification = None
        await self.db.flush()
        await self.db.commit()
        await self.db.refresh(gen)

        svc = ScaffoldingLifecycleService()
        with pytest.raises(GenerationNotReadyError):
            await svc.scaffold_generation(
                self.db,
                project_id=self.project_id,
                generation_id=gen.id,
                workspace_root=tmp_path / "ws",
                engine=_engine(),
            )

    async def test_foreign_project_generation_rejected(
        self, anyio_backend, tmp_path
    ):
        gen = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="GENERATED",
        )
        svc = ScaffoldingLifecycleService()
        foreign_id = uuid.uuid4()
        with pytest.raises(Exception):
            await svc.scaffold_generation(
                self.db,
                project_id=foreign_id,
                generation_id=gen.id,
                workspace_root=tmp_path / "ws",
                engine=_engine(),
            )

    async def test_idempotent_rerun_no_duplicate_rows(
        self, anyio_backend, tmp_path
    ):
        gen = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="GENERATED",
        )
        svc = ScaffoldingLifecycleService()
        ws = tmp_path / "ws"
        await svc.scaffold_generation(
            self.db,
            project_id=self.project_id,
            generation_id=gen.id,
            workspace_root=ws,
            engine=_engine(),
        )

        app_repo = ApplicationRepository()
        app = await app_repo.get_by_source_plan(
            self.db, self.project_id, gen.source_plan_id
        )
        arts_before = await app_repo.list_artifacts_by_application(
            self.db, app.id
        )
        count_before = len(arts_before)

        with pytest.raises(ExistingArtifactError):
            await svc.scaffold_generation(
                self.db,
                project_id=self.project_id,
                generation_id=gen.id,
                workspace_root=ws,
                engine=_engine(),
            )

        arts_after = await app_repo.list_artifacts_by_application(
            self.db, app.id
        )
        assert len(arts_after) == count_before

    async def test_modules_only_from_spec(self, anyio_backend, tmp_path):
        gen = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="GENERATED",
        )
        svc = ScaffoldingLifecycleService()
        await svc.scaffold_generation(
            self.db,
            project_id=self.project_id,
            generation_id=gen.id,
            workspace_root=tmp_path / "ws",
            engine=_engine(),
        )

        app_repo = ApplicationRepository()
        app = await app_repo.get_by_source_plan(
            self.db, self.project_id, gen.source_plan_id
        )
        modules = await app_repo.list_modules_by_application(self.db, app.id)
        assert sorted(m.module_code for m in modules) == ["core", "data"]

    async def test_workspace_content_matches_hash(
        self, anyio_backend, tmp_path
    ):
        gen = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="GENERATED",
        )
        svc = ScaffoldingLifecycleService()
        result = await svc.scaffold_generation(
            self.db,
            project_id=self.project_id,
            generation_id=gen.id,
            workspace_root=tmp_path / "ws",
            engine=_engine(),
        )

        for rec in result.artifacts:
            file_path = tmp_path / "ws" / rec.path
            content = file_path.read_bytes()
            assert hashlib.sha256(content).hexdigest() == rec.sha256
            assert len(content) == rec.size


# =====================================================================
# 2. TestGeneratePipeline
# =====================================================================

@pytest.mark.anyio
class TestGeneratePipeline:
    """Tests for the full ``generate`` pipeline."""

    @pytest.fixture(autouse=True)
    async def _db_session(self, anyio_backend):
        async with async_session_maker() as session:
            self.db = session
            yield

    @pytest.fixture(autouse=True)
    async def _seed(self, anyio_backend):
        self.ctx = await _seed_full(self.db)
        self.project_id = self.ctx["project"].id

    async def test_generate_creates_generation_and_artifacts(
        self, anyio_backend, tmp_path
    ):
        spec_dict = _canonical_spec(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        svc = ScaffoldingLifecycleService()
        result = await svc.generate(
            self.db,
            project_id=self.project_id,
            specification=spec_dict,
            workspace_root=tmp_path / "ws",
            engine=_engine(),
            source_plan_id=self.ctx["plan"].id,
            template_id=self.ctx["template"].id,
            technology_profile_id=self.ctx["profile"].id,
            agent_type="test",
            agent_version="0.0.1",
            prompt_version="1.0",
            provider="test",
            model="test-model",
        )

        assert result.generation_status == "GENERATED"
        assert len(result.artifacts) > 0

        gen_repo = ApplicationGenerationRepository()
        gen = await gen_repo.get_by_id(
            self.db, self.project_id, uuid.UUID(result.generation_id)
        )
        assert gen.specification is not None
        assert gen.completed_at is not None
        assert gen.latency_ms is None

    async def test_generate_records_failed_on_scaffold_error(
        self, anyio_backend, tmp_path
    ):
        class BoomRenderer:
            def render(self, artifact):
                raise RuntimeError("boom api_key=SECRET42")

        svc = ScaffoldingLifecycleService()
        with pytest.raises(ScaffoldingPreflightError):
            await svc.generate(
                self.db,
                project_id=self.project_id,
                specification=_canonical_spec(
                    self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
                ),
                workspace_root=tmp_path / "ws",
                engine=ScaffoldingEngine(BoomRenderer()),
                source_plan_id=self.ctx["plan"].id,
                template_id=self.ctx["template"].id,
                technology_profile_id=self.ctx["profile"].id,
                agent_type="test",
                agent_version="0.0.1",
                prompt_version="1.0",
                provider="test",
                model="test-model",
            )

        gen_repo = ApplicationGenerationRepository()
        gen_list = await gen_repo.list_by_project(
            self.db, self.project_id
        )
        latest = gen_list[0]
        assert latest.status == "FAILED"
        assert latest.error_code == "ScaffoldingPreflightError"
        assert "SECRET42" not in (latest.error_message or "")
        assert "Traceback" not in (latest.error_message or "")

    async def test_generate_records_failed_post_commit(
        self, anyio_backend, tmp_path
    ):
        original = ApplicationRepository.create_artifact
        plan_id = self.ctx["plan"].id
        template_id = self.ctx["template"].id
        profile_id = self.ctx["profile"].id

        async def fail_on_create(self_repo, **kwargs):
            raise RuntimeError("db write failed")

        svc = ScaffoldingLifecycleService()
        with patch.object(
            ApplicationRepository, "create_artifact", fail_on_create
        ):
            with pytest.raises(RuntimeError, match="db write failed"):
                await svc.generate(
                    self.db,
                    project_id=self.project_id,
                    specification=_canonical_spec(
                        self.ctx["plan"],
                        self.ctx["template"],
                        self.ctx["profile"],
                    ),
                    workspace_root=tmp_path / "ws",
                    engine=_engine(),
                    source_plan_id=plan_id,
                    template_id=template_id,
                    technology_profile_id=profile_id,
                    agent_type="test",
                    agent_version="0.0.1",
                    prompt_version="1.0",
                    provider="test",
                    model="test-model",
                )

        gen_repo = ApplicationGenerationRepository()
        gen_list = await gen_repo.list_by_project(
            self.db, self.project_id
        )
        latest = gen_list[0]
        assert latest.status == "FAILED"
        assert latest.specification is None

        app_repo = ApplicationRepository()
        app = await app_repo.get_by_source_plan(
            self.db, self.project_id, plan_id
        )
        if app is not None:
            arts = await app_repo.list_artifacts_by_application(
                self.db, app.id
            )
            assert arts == []

    async def test_generate_marks_failed_when_validation_rejects(
        self, anyio_backend, tmp_path
    ):
        bad_spec = {
            **_canonical_spec(
                self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
            ),
            "traceability": {
                "requirement_codes": ["FR-999"],
                "architecture_component_codes": [],
                "architecture_api_codes": [],
                "architecture_data_entity_codes": [],
                "task_codes": [],
            },
        }
        svc = ScaffoldingLifecycleService()
        with pytest.raises(GenerationSpecificationUnacceptableError):
            await svc.generate(
                self.db,
                project_id=self.project_id,
                specification=bad_spec,
                workspace_root=tmp_path / "ws",
                engine=_engine(),
                source_plan_id=self.ctx["plan"].id,
                template_id=self.ctx["template"].id,
                technology_profile_id=self.ctx["profile"].id,
                agent_type="test",
                agent_version="0.0.1",
                prompt_version="1.0",
                provider="test",
                model="test-model",
            )

        gen_repo = ApplicationGenerationRepository()
        gen_list = await gen_repo.list_by_project(
            self.db, self.project_id
        )
        latest = gen_list[0]
        assert latest.status == "FAILED"

    async def test_generate_reuses_application_for_same_source_plan(
        self, anyio_backend, tmp_path
    ):
        svc = ScaffoldingLifecycleService()
        kwargs = dict(
            workspace_root=tmp_path / "ws1",
            engine=_engine(),
            source_plan_id=self.ctx["plan"].id,
            template_id=self.ctx["template"].id,
            technology_profile_id=self.ctx["profile"].id,
            agent_type="test",
            agent_version="0.0.1",
            prompt_version="1.0",
            provider="test",
            model="test-model",
        )
        spec_dict = _canonical_spec(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        r1 = await svc.generate(
            self.db,
            project_id=self.project_id,
            specification=spec_dict,
            **kwargs,
        )
        r2 = await svc.generate(
            self.db,
            project_id=self.project_id,
            specification=spec_dict,
            workspace_root=tmp_path / "ws2",
            engine=_engine(),
            source_plan_id=self.ctx["plan"].id,
            template_id=self.ctx["template"].id,
            technology_profile_id=self.ctx["profile"].id,
            agent_type="test",
            agent_version="0.0.1",
            prompt_version="1.0",
            provider="test",
            model="test-model",
        )
        assert r1.application_id == r2.application_id

    async def test_generate_cross_generation_same_path(
        self, anyio_backend, tmp_path
    ):
        svc = ScaffoldingLifecycleService()
        spec_dict = _canonical_spec(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        r1 = await svc.generate(
            self.db,
            project_id=self.project_id,
            specification=spec_dict,
            workspace_root=tmp_path / "ws1",
            engine=_engine(),
            source_plan_id=self.ctx["plan"].id,
            template_id=self.ctx["template"].id,
            technology_profile_id=self.ctx["profile"].id,
            agent_type="test",
            agent_version="0.0.1",
            prompt_version="1.0",
            provider="test",
            model="test-model",
        )
        r2 = await svc.generate(
            self.db,
            project_id=self.project_id,
            specification=spec_dict,
            workspace_root=tmp_path / "ws2",
            engine=_engine(),
            source_plan_id=self.ctx["plan"].id,
            template_id=self.ctx["template"].id,
            technology_profile_id=self.ctx["profile"].id,
            agent_type="test",
            agent_version="0.0.1",
            prompt_version="1.0",
            provider="test",
            model="test-model",
        )

        app_repo = ApplicationRepository()
        gen1_id = uuid.UUID(r1.generation_id)
        gen2_id = uuid.UUID(r2.generation_id)
        arts1 = await app_repo.list_artifacts_by_generation(
            self.db, self.project_id, gen1_id
        )
        arts2 = await app_repo.list_artifacts_by_generation(
            self.db, self.project_id, gen2_id
        )
        paths1 = {a.artifact_path for a in arts1}
        paths2 = {a.artifact_path for a in arts2}
        assert paths1 == paths2
        assert gen1_id != gen2_id

        for a1 in arts1:
            a2_match = [a for a in arts2 if a.artifact_path == a1.artifact_path]
            assert len(a2_match) == 1
            assert a2_match[0].generation_id == gen2_id

    async def test_generate_deterministic_metadata(
        self, anyio_backend, tmp_path
    ):
        svc = ScaffoldingLifecycleService()
        spec_dict = _canonical_spec(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        base_kwargs = dict(
            source_plan_id=self.ctx["plan"].id,
            template_id=self.ctx["template"].id,
            technology_profile_id=self.ctx["profile"].id,
            agent_type="test",
            agent_version="0.0.1",
            prompt_version="1.0",
            provider="test",
            model="test-model",
        )
        r1 = await svc.generate(
            self.db,
            project_id=self.project_id,
            specification=spec_dict,
            workspace_root=tmp_path / "ws1",
            engine=_engine(),
            **base_kwargs,
        )
        r2 = await svc.generate(
            self.db,
            project_id=self.project_id,
            specification=spec_dict,
            workspace_root=tmp_path / "ws2",
            engine=_engine(),
            **base_kwargs,
        )

        d1 = r1.as_dict()
        d2 = r2.as_dict()
        assert d1["artifacts"] == d2["artifacts"]

    async def test_generate_isolated_by_project(
        self, anyio_backend, tmp_path
    ):
        svc = ScaffoldingLifecycleService()
        spec_dict = _canonical_spec(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        result = await svc.generate(
            self.db,
            project_id=self.project_id,
            specification=spec_dict,
            workspace_root=tmp_path / "ws",
            engine=_engine(),
            source_plan_id=self.ctx["plan"].id,
            template_id=self.ctx["template"].id,
            technology_profile_id=self.ctx["profile"].id,
            agent_type="test",
            agent_version="0.0.1",
            prompt_version="1.0",
            provider="test",
            model="test-model",
        )

        app_repo = ApplicationRepository()
        gen_id = uuid.UUID(result.generation_id)
        foreign_project_id = uuid.uuid4()
        foreign_arts = await app_repo.list_artifacts_by_generation(
            self.db, foreign_project_id, gen_id
        )
        assert foreign_arts == []


# =====================================================================
# 3. TestSchemaMigrationConstraints
# =====================================================================

@pytest.mark.anyio
class TestSchemaMigrationConstraints:
    """DB-level constraint tests for the partial unique indexes."""

    @pytest.fixture(autouse=True)
    async def _db_session(self, anyio_backend):
        async with async_session_maker() as session:
            self.db = session
            yield

    @pytest.fixture(autouse=True)
    async def _seed(self, anyio_backend):
        self.ctx = await _seed_full(self.db)
        self.project_id = self.ctx["project"].id

    async def test_legacy_duplicate_path_still_rejected(self, anyio_backend):
        gen = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="GENERATED",
        )
        app_repo = ApplicationRepository()
        app = await _make_application(
            self.db,
            project_id=self.project_id,
            source_plan_id=gen.source_plan_id,
        )
        app_service = ApplicationService()

        await app_service.create_artifact(
            self.db,
            project_id=self.project_id,
            application_id=app.id,
            artifact_path="legacy/dup.py",
        )

        with pytest.raises(IntegrityError):
            await app_service.create_artifact(
                self.db,
                project_id=self.project_id,
                application_id=app.id,
                artifact_path="legacy/dup.py",
            )

    async def test_same_path_different_generations_allowed(
        self, anyio_backend
    ):
        gen1 = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="GENERATED",
        )
        gen2 = await _start_generation(
            self.db,
            project_id=self.project_id,
            plan=self.ctx["plan"],
            template=self.ctx["template"],
            profile=self.ctx["profile"],
            status="GENERATED",
        )

        app_repo = ApplicationRepository()
        app = await _make_application(
            self.db,
            project_id=self.project_id,
            source_plan_id=self.ctx["plan"].id,
        )
        assert app is not None

        await app_repo.create_artifact(
            self.db,
            application_id=app.id,
            generation_id=gen1.id,
            artifact_path="shared/file.py",
            status="GENERATED",
            size=10,
            sha256="a" * 64,
        )
        await app_repo.create_artifact(
            self.db,
            application_id=app.id,
            generation_id=gen2.id,
            artifact_path="shared/file.py",
            status="GENERATED",
            size=20,
            sha256="b" * 64,
        )
        await self.db.flush()


# =====================================================================
# 4. TestErrorSecurity
# =====================================================================

@pytest.mark.anyio
class TestErrorSecurity:
    """Ensure failed generations never leak secrets or tracebacks."""

    @pytest.fixture(autouse=True)
    async def _db_session(self, anyio_backend):
        async with async_session_maker() as session:
            self.db = session
            yield

    @pytest.fixture(autouse=True)
    async def _seed(self, anyio_backend):
        self.ctx = await _seed_full(self.db)
        self.project_id = self.ctx["project"].id

    async def test_failed_message_scrubbed(self, anyio_backend, tmp_path):
        class SecretRenderer:
            def render(self, artifact):
                raise ValueError(
                    "boom password=hunter2 api_key=sk_live_SECRET123"
                )

        svc = ScaffoldingLifecycleService()
        with pytest.raises(ScaffoldingPreflightError):
            await svc.generate(
                self.db,
                project_id=self.project_id,
                specification=_canonical_spec(
                    self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
                ),
                workspace_root=tmp_path / "ws",
                engine=ScaffoldingEngine(SecretRenderer()),
                source_plan_id=self.ctx["plan"].id,
                template_id=self.ctx["template"].id,
                technology_profile_id=self.ctx["profile"].id,
                agent_type="test",
                agent_version="0.0.1",
                prompt_version="1.0",
                provider="test",
                model="test-model",
            )

        gen_repo = ApplicationGenerationRepository()
        gen_list = await gen_repo.list_by_project(
            self.db, self.project_id
        )
        latest = gen_list[0]
        assert latest.status == "FAILED"
        msg = latest.error_message or ""
        assert "hunter2" not in msg
        assert "sk_live_SECRET123" not in msg
        assert "Traceback" not in msg


# =====================================================================
# 5. Alembic single-head assertion
# =====================================================================

class TestAlembicSingleHead:
    def test_no_new_alembic_head(self):
        """The alembic graph must have exactly one head: 7a3e5b91c2d4."""
        from pathlib import Path
        versions_dir = (
            Path(__file__).resolve().parent.parent / "alembic" / "versions"
        )
        revisions: Dict[str, Optional[str]] = {}
        for path in versions_dir.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            rev_m = re.search(r"revision[^\n]*=\s*['\"]([^'\"]+)['\"]", text)
            if not rev_m:
                continue
            rev = rev_m.group(1)
            down_m = re.search(
                r"down_revision[^\n]*=\s*(?:['\"]([^'\"]+)['\"]|None)",
                text,
            )
            down = down_m.group(1) if (down_m and down_m.group(1)) else None
            revisions[rev] = down
        parents = {down for down in revisions.values() if down}
        assert parents.issubset(revisions), (
            "alembic graph references an unknown parent revision"
        )
        heads = set(revisions) - parents
        assert heads == {"7a3e5b91c2d4"}
