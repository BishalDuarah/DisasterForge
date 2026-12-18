"""
Sprint 5.4C — Generation Readiness Gate Test Suite.

Tests the deterministic, read-only generation-readiness gate:
``check_generation_readiness`` on ``ApplicationGenerationService`` and the
module-level ``check_generation_readiness`` convenience function.

The readiness gate is the final validation boundary before deterministic
scaffolding.  It combines:
  1. status eligibility
  2. persisted specification parsing
  3. authoritative provenance verification
  4. semantic validation
  5. generation-readiness rules

Out of scope: REST endpoints, filesystem, scaffolding, Gemini, DB mutation
during validation, code generation, template rendering.

Covers:
   1.  Basic readiness (valid generated → ready, warnings don't block).
   2.  Status eligibility (RUNNING/FAILED not ready, GENERATED proceeds).
   3.  Missing / empty specification.
   4.  Validation delegation (invalid spec, provenance, traceability, deps,
       template/profile, secrets).
   5.  Provenance mismatches (plan id/version, template, profile).
   6.  Isolation (foreign-project, nonexistent, generation-ID selection).
   7.  Read-only guarantee (no mutation of records, timestamps, rows).
   8.  Determinism (same state → same result, deterministic error ordering).
   9.  Infrastructure errors (database failures not silently swallowed).
  10.  Module-level convenience API.
"""
import copy
import uuid
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select, func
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
from app.models.template import ApplicationTemplate, TechnologyProfile
from app.models.requirement import Requirement
from app.models.application_generation import ApplicationGeneration
from app.schemas.generation_specification import GenerationSpecification
from app.services.application_generation import (
    ApplicationGenerationService,
    GenerationNotFoundError,
    GenerationNotEligibleError,
    GenerationSpecificationInvalidError,
    application_generation_service,
    check_generation_readiness as module_level_check_generation_readiness,
    validate_persisted_generation,
)


# =========================================================================
# Helpers — deterministic seed builders (reused from 5.4B)
# =========================================================================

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
# Full context seed
# ---------------------------------------------------------------------------

async def _seed_full(
    session: AsyncSession,
    suffix: str = "",
    template_configuration: Optional[Dict[str, Any]] = None,
    profile_configuration: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Seed a complete, canonical generation context and commit."""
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
    tpl = _template(tpl_code, "1.0", "ACTIVE", template_configuration)
    prof = _profile(prof_code, "1.0", "ACTIVE", profile_configuration)
    session.add(tpl)
    session.add(prof)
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


# ---------------------------------------------------------------------------
# Spec builder
# ---------------------------------------------------------------------------

def _canonical_persisted_spec(
    plan: ProjectPlan,
    template: ApplicationTemplate,
    profile: TechnologyProfile,
) -> Dict[str, Any]:
    """Canonical spec dict aligned to the seeded context."""
    return {
        "schema_version": "1.0",
        "application": {
            "name": "Sample Generic Application",
            "description": (
                "A generic sample application for deterministic testing."
            ),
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
                    "architecture_data_entity_codes": [
                        "ENT-001", "ENT-002",
                    ],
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
                "dependencies": [
                    {
                        "source_artifact_code": "validation_service",
                        "target_artifact_code": "validation_model",
                        "dependency_type": "IMPORT",
                    },
                ],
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
                "dependencies": [
                    {
                        "source_artifact_code": "app_tests",
                        "target_artifact_code": "app_entry",
                        "dependency_type": "IMPORT",
                    },
                ],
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
            "requirement_codes": [
                "FR-001", "FR-002", "FR-003", "NFR-001",
            ],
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


async def _seed_and_persist(
    session: AsyncSession,
    suffix: str = "",
    template_configuration: Optional[Dict[str, Any]] = None,
    profile_configuration: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Seed full context and persist a canonical generation. Returns the ctx
    dict augmented with ``generation``."""
    ctx = await _seed_full(
        session, suffix, template_configuration, profile_configuration
    )
    service = ApplicationGenerationService()
    gen = await service.start_generation(
        db=session,
        project_id=ctx["project"].id,
        source_plan_id=ctx["plan"].id,
        template_id=ctx["template"].id,
        technology_profile_id=ctx["profile"].id,
        agent_type="test-agent",
        agent_version="v1",
        prompt_version="1",
        provider="mock",
        model="mock-model",
        input_snapshot={
            "project": {},
            "requirements": [],
            "architecture": {},
            "project_plan": {},
            "template": {},
            "technology_profile": {},
        },
        created_by=ctx["user"].id,
    )
    spec_dict = _canonical_persisted_spec(
        ctx["plan"], ctx["template"], ctx["profile"]
    )
    await service.complete_generation(
        db=session,
        project_id=ctx["project"].id,
        generation_id=gen.id,
        specification=spec_dict,
    )
    generation = await service.get_generation(
        session, ctx["project"].id, gen.id
    )
    ctx["generation"] = generation
    ctx["spec_dict"] = spec_dict
    return ctx


async def _tamper_spec(
    session: AsyncSession,
    generation: ApplicationGeneration,
    spec_dict: Dict[str, Any],
) -> None:
    """Replace a generation's specification via direct DB write and commit."""
    generation.specification = spec_dict
    session.add(generation)
    await session.flush()
    await session.commit()


async def _snapshot_generation(
    session: AsyncSession,
    project_id: uuid.UUID,
    generation_id: uuid.UUID,
) -> Dict[str, Any]:
    """Snapshot mutable fields of a generation record in a fresh read."""
    svc = ApplicationGenerationService()
    gen = await svc.get_generation(session, project_id, generation_id)
    return {
        "status": gen.status,
        "specification": (
            copy.deepcopy(gen.specification)
            if gen.specification
            else None
        ),
        "completed_at": gen.completed_at,
        "created_at": gen.created_at,
    }


async def _count_table(session: AsyncSession, model) -> int:
    result = await session.execute(
        select(func.count()).select_from(model)
    )
    return result.scalar_one()


# =========================================================================
# 1. Basic readiness
# =========================================================================

class TestBasicReadiness:
    @pytest.mark.anyio
    async def test_valid_generated_generation_is_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            result = await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            assert result.valid is True
            assert result.errors == ()

    @pytest.mark.anyio
    async def test_valid_generated_generation_readiness_via_service(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            svc = ApplicationGenerationService()
            result = await svc.check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            assert result.valid is True

    @pytest.mark.anyio
    async def test_warnings_do_not_block_readiness(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            result = await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            # Even if warnings exist, readiness should still be valid
            # (warnings are non-blocking by design).
            assert result.valid is True

    @pytest.mark.anyio
    async def test_readiness_result_is_frozen(self):
        """ValidationResult is a frozen dataclass — verify immutability."""
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            result = await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            with pytest.raises(AttributeError):
                result.valid = False  # type: ignore[misc]


# =========================================================================
# 2. Status eligibility
# =========================================================================

class TestStatusEligibility:
    @pytest.mark.anyio
    async def test_running_not_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_full(session)
            service = ApplicationGenerationService()
            gen = await service.start_generation(
                db=session,
                project_id=ctx["project"].id,
                source_plan_id=ctx["plan"].id,
                template_id=ctx["template"].id,
                technology_profile_id=ctx["profile"].id,
                agent_type="test",
                agent_version="v1",
                prompt_version="1",
                provider="mock",
                model="mock",
                input_snapshot={
                    "project": {},
                    "requirements": [],
                    "architecture": {},
                    "project_plan": {},
                    "template": {},
                    "technology_profile": {},
                },
            )
            result = await module_level_check_generation_readiness(
                session, ctx["project"].id, gen.id
            )
            assert result.valid is False
            assert any("RUNNING" in e for e in result.errors)

    @pytest.mark.anyio
    async def test_failed_not_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_full(session)
            service = ApplicationGenerationService()
            gen = await service.start_generation(
                db=session,
                project_id=ctx["project"].id,
                source_plan_id=ctx["plan"].id,
                template_id=ctx["template"].id,
                technology_profile_id=ctx["profile"].id,
                agent_type="test",
                agent_version="v1",
                prompt_version="1",
                provider="mock",
                model="mock",
                input_snapshot={
                    "project": {},
                    "requirements": [],
                    "architecture": {},
                    "project_plan": {},
                    "template": {},
                    "technology_profile": {},
                },
            )
            await service.fail_generation(
                db=session,
                project_id=ctx["project"].id,
                generation_id=gen.id,
                error_code="E",
                error_message="msg",
            )
            result = await module_level_check_generation_readiness(
                session, ctx["project"].id, gen.id
            )
            assert result.valid is False
            assert any("FAILED" in e for e in result.errors)

    @pytest.mark.anyio
    async def test_generated_validation_proceeds(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            result = await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            assert result.valid is True

    @pytest.mark.anyio
    async def test_running_not_ready_with_elaborate_message(self):
        async with async_session_maker() as session:
            ctx = await _seed_full(session)
            service = ApplicationGenerationService()
            gen = await service.start_generation(
                db=session,
                project_id=ctx["project"].id,
                source_plan_id=ctx["plan"].id,
                template_id=ctx["template"].id,
                technology_profile_id=ctx["profile"].id,
                agent_type="test",
                agent_version="v1",
                prompt_version="1",
                provider="mock",
                model="mock",
                input_snapshot={
                    "project": {},
                    "requirements": [],
                    "architecture": {},
                    "project_plan": {},
                    "template": {},
                    "technology_profile": {},
                },
            )
            result = await module_level_check_generation_readiness(
                session, ctx["project"].id, gen.id
            )
            assert result.valid is False
            assert any("still in progress" in e.lower() for e in result.errors)

    @pytest.mark.anyio
    async def test_failed_not_ready_with_elaborate_message(self):
        async with async_session_maker() as session:
            ctx = await _seed_full(session)
            service = ApplicationGenerationService()
            gen = await service.start_generation(
                db=session,
                project_id=ctx["project"].id,
                source_plan_id=ctx["plan"].id,
                template_id=ctx["template"].id,
                technology_profile_id=ctx["profile"].id,
                agent_type="test",
                agent_version="v1",
                prompt_version="1",
                provider="mock",
                model="mock",
                input_snapshot={
                    "project": {},
                    "requirements": [],
                    "architecture": {},
                    "project_plan": {},
                    "template": {},
                    "technology_profile": {},
                },
            )
            await service.fail_generation(
                db=session,
                project_id=ctx["project"].id,
                generation_id=gen.id,
                error_code="E",
                error_message="msg",
            )
            result = await module_level_check_generation_readiness(
                session, ctx["project"].id, gen.id
            )
            assert result.valid is False
            assert any("has failed" in e.lower() for e in result.errors)


# =========================================================================
# 3. Missing / empty specification
# =========================================================================

class TestMissingSpecification:
    @pytest.mark.anyio
    async def test_generated_without_specification_not_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            ctx["generation"].specification = None
            session.add(ctx["generation"])
            await session.flush()
            await session.commit()
            result = await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            assert result.valid is False
            assert any(
                "invalid" in e.lower() or "no persisted" in e.lower()
                for e in result.errors
            )

    @pytest.mark.anyio
    async def test_generated_with_corrupt_spec_not_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            ctx["generation"].specification = "not a dict"
            session.add(ctx["generation"])
            await session.flush()
            await session.commit()
            result = await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            assert result.valid is False
            # The readiness gate catches GenerationSpecificationInvalidError
            # and returns a not-ready result, not an exception.
            assert result.errors


# =========================================================================
# 4. Validation delegation
# =========================================================================

class TestValidationDelegation:
    @pytest.mark.anyio
    async def test_invalid_specification_not_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["application"]["description"] = (
                "the api_key=SUPER_SECRET_123"
            )
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await module_level_check_generation_readiness(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any(
                    "secret" in e.lower() for e in result.errors
                )

    @pytest.mark.anyio
    async def test_provenance_mismatch_not_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["project_plan_provenance"]["project_plan_id"] = str(
                uuid.uuid4()
            )
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await module_level_check_generation_readiness(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any(
                    "project plan provenance" in e.lower()
                    for e in result.errors
                )

    @pytest.mark.anyio
    async def test_source_drift_not_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["project_plan_provenance"]["project_plan_version"] = "999"
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await module_level_check_generation_readiness(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any(
                    "version does not match" in e for e in result.errors
                )

    @pytest.mark.anyio
    async def test_traceability_failure_not_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["traceability"]["requirement_codes"].append("FR-999")
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await module_level_check_generation_readiness(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("FR-999" in e for e in result.errors)

    @pytest.mark.anyio
    async def test_dependency_cycle_not_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["artifacts"] = [
                {
                    "code": "artifact_a",
                    "path": "cycle/a.py",
                    "artifact_type": "SOURCE",
                    "module_code": "core",
                    "language": "python",
                    "dependencies": [
                        {
                            "source_artifact_code": "artifact_a",
                            "target_artifact_code": "artifact_b",
                            "dependency_type": "IMPORT",
                        },
                    ],
                },
                {
                    "code": "artifact_b",
                    "path": "cycle/b.py",
                    "artifact_type": "SOURCE",
                    "module_code": "core",
                    "language": "python",
                    "dependencies": [
                        {
                            "source_artifact_code": "artifact_b",
                            "target_artifact_code": "artifact_a",
                            "dependency_type": "IMPORT",
                        },
                    ],
                },
            ]
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await module_level_check_generation_readiness(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False

    @pytest.mark.anyio
    async def test_template_profile_incompatibility_not_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(
                session,
                profile_configuration={"ecosystems": ["pypi"]},
            )
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["external_dependencies"] = [
                {"name": "react", "ecosystem": "npm"},
            ]
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await module_level_check_generation_readiness(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any(
                    "ecosystem" in e.lower() for e in result.errors
                )

    @pytest.mark.anyio
    async def test_secret_detected_not_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["artifacts"][0]["configuration"] = {
                "api_key": "sk-12345",
            }
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await module_level_check_generation_readiness(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                # Must not leak the secret
                assert "sk-12345" not in " ".join(result.errors)


# =========================================================================
# 5. Provenance mismatches
# =========================================================================

class TestProvenanceReadiness:
    @pytest.mark.anyio
    async def test_plan_id_mismatch(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["project_plan_provenance"]["project_plan_id"] = str(
                uuid.uuid4()
            )
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await module_level_check_generation_readiness(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False

    @pytest.mark.anyio
    async def test_plan_version_mismatch(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["project_plan_provenance"]["project_plan_version"] = "999"
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await module_level_check_generation_readiness(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any(
                    "version does not match" in e for e in result.errors
                )

    @pytest.mark.anyio
    async def test_template_mismatch(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["template_provenance"]["template_code"] = "wrong-tpl"
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await module_level_check_generation_readiness(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any(
                    "template provenance" in e.lower()
                    for e in result.errors
                )

    @pytest.mark.anyio
    async def test_profile_mismatch(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["technology_profile_provenance"][
                "technology_profile_code"
            ] = "wrong-prof"
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await module_level_check_generation_readiness(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any(
                    "technology profile provenance" in e.lower()
                    for e in result.errors
                )


# =========================================================================
# 6. Isolation
# =========================================================================

class TestIsolation:
    @pytest.mark.anyio
    async def test_foreign_project_generation_rejected(self):
        async with async_session_maker() as session:
            ctx_a = await _seed_and_persist(session, "A")
            ctx_b = await _seed_full(session, "B")
            with pytest.raises(GenerationNotFoundError):
                await module_level_check_generation_readiness(
                    session,
                    ctx_b["project"].id,
                    ctx_a["generation"].id,
                )

    @pytest.mark.anyio
    async def test_nonexistent_generation_handled_safely(self):
        async with async_session_maker() as session:
            ctx = await _seed_full(session)
            with pytest.raises(GenerationNotFoundError):
                await module_level_check_generation_readiness(
                    session, ctx["project"].id, uuid.uuid4()
                )

    @pytest.mark.anyio
    async def test_generation_id_selects_requested_not_latest(self):
        """Calling readiness for generation 1 validates generation 1, even if
        generation 2 exists in the same project."""
        async with async_session_maker() as session:
            ctx = await _seed_full(session)
            service = ApplicationGenerationService()
            # First generation (RUNNING → GENERATED with valid spec)
            gen1 = await service.start_generation(
                db=session,
                project_id=ctx["project"].id,
                source_plan_id=ctx["plan"].id,
                template_id=ctx["template"].id,
                technology_profile_id=ctx["profile"].id,
                agent_type="test",
                agent_version="v1",
                prompt_version="1",
                provider="mock",
                model="mock",
                input_snapshot={
                    "project": {},
                    "requirements": [],
                    "architecture": {},
                    "project_plan": {},
                    "template": {},
                    "technology_profile": {},
                },
            )
            spec1 = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            await service.complete_generation(
                db=session,
                project_id=ctx["project"].id,
                generation_id=gen1.id,
                specification=spec1,
            )
            # Second generation (stays RUNNING)
            gen2 = await service.start_generation(
                db=session,
                project_id=ctx["project"].id,
                source_plan_id=ctx["plan"].id,
                template_id=ctx["template"].id,
                technology_profile_id=ctx["profile"].id,
                agent_type="test",
                agent_version="v1",
                prompt_version="1",
                provider="mock",
                model="mock",
                input_snapshot={
                    "project": {},
                    "requirements": [],
                    "architecture": {},
                    "project_plan": {},
                    "template": {},
                    "technology_profile": {},
                },
            )
            await session.commit()
            # Readiness for gen1 should succeed
            result1 = await module_level_check_generation_readiness(
                session, ctx["project"].id, gen1.id
            )
            assert result1.valid is True
            # Readiness for gen2 should report RUNNING
            result2 = await module_level_check_generation_readiness(
                session, ctx["project"].id, gen2.id
            )
            assert result2.valid is False
            assert any("RUNNING" in e for e in result2.errors)


# =========================================================================
# 7. Read-only guarantee
# =========================================================================

class TestReadOnly:
    @pytest.mark.anyio
    async def test_readiness_does_not_mutate_generation_record(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            before = await _snapshot_generation(
                session, ctx["project"].id, ctx["generation"].id
            )
            await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            after = await _snapshot_generation(
                session, ctx["project"].id, ctx["generation"].id
            )
            assert before == after

    @pytest.mark.anyio
    async def test_readiness_creates_no_new_generation_rows(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            count_before = await _count_table(
                session, ApplicationGeneration
            )
            await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            count_after = await _count_table(
                session, ApplicationGeneration
            )
            assert count_before == count_after

    @pytest.mark.anyio
    async def test_readiness_does_not_mutate_source_plan(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            plan = ctx["plan"]
            before_status = plan.status
            before_version = plan.version
            await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            svc = ApplicationGenerationService()
            reloaded = await svc.plan_repo.get_plan_by_id(
                session, ctx["project"].id, plan.id
            )
            assert reloaded.status == before_status
            assert reloaded.version == before_version

    @pytest.mark.anyio
    async def test_readiness_does_not_mutate_template(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            tpl = ctx["template"]
            before_status = tpl.status
            before_version = tpl.version
            await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            svc = ApplicationGenerationService()
            reloaded = await svc.template_repo.get_by_id(
                session, tpl.id
            )
            assert reloaded.status == before_status
            assert reloaded.version == before_version

    @pytest.mark.anyio
    async def test_readiness_does_not_mutate_technology_profile(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            prof = ctx["profile"]
            before_status = prof.status
            before_version = prof.version
            await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            svc = ApplicationGenerationService()
            reloaded = await svc.profile_repo.get_by_id(
                session, prof.id
            )
            assert reloaded.status == before_status
            assert reloaded.version == before_version

    @pytest.mark.anyio
    async def test_readiness_does_not_mutate_specification(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            before_spec = copy.deepcopy(
                ctx["generation"].specification
            )
            await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            svc = ApplicationGenerationService()
            gen = await svc.get_generation(
                session, ctx["project"].id, ctx["generation"].id
            )
            assert gen.specification == before_spec


# =========================================================================
# 8. Determinism
# =========================================================================

class TestDeterminism:
    @pytest.mark.anyio
    async def test_same_state_yields_same_result(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            r1 = await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            async with async_session_maker() as fresh:
                r2 = await module_level_check_generation_readiness(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
            assert r1.as_dict() == r2.as_dict()

    @pytest.mark.anyio
    async def test_tampered_state_yields_same_result(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["traceability"]["requirement_codes"].append("FR-999")
            await _tamper_spec(session, ctx["generation"], spec)

            async with async_session_maker() as f1:
                r1 = await module_level_check_generation_readiness(
                    f1, ctx["project"].id, ctx["generation"].id
                )
            async with async_session_maker() as f2:
                r2 = await module_level_check_generation_readiness(
                    f2, ctx["project"].id, ctx["generation"].id
                )
            assert r1.as_dict() == r2.as_dict()

    @pytest.mark.anyio
    async def test_readiness_returns_deterministic_error_ordering(self):
        """Multiple provenance errors should appear in a fixed order:
        plan -> template -> profile."""
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["project_plan_provenance"]["project_plan_id"] = str(
                uuid.uuid4()
            )
            spec["template_provenance"]["template_code"] = "wrong-tpl"
            spec["technology_profile_provenance"][
                "technology_profile_code"
            ] = "wrong-prof"
            await _tamper_spec(session, ctx["generation"], spec)

            async with async_session_maker() as fresh:
                result = await module_level_check_generation_readiness(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                errors = result.errors
                plan_idx = next(
                    i
                    for i, e in enumerate(errors)
                    if "project plan provenance" in e.lower()
                )
                tpl_idx = next(
                    i
                    for i, e in enumerate(errors)
                    if "template provenance" in e.lower()
                )
                prof_idx = next(
                    i
                    for i, e in enumerate(errors)
                    if "technology profile provenance" in e.lower()
                )
                assert plan_idx < tpl_idx < prof_idx

    @pytest.mark.anyio
    async def test_readiness_result_json_safe(self):
        """The result should be JSON-serializable."""
        import json

        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            result = await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            dumped = result.as_dict()
            serialized = json.dumps(dumped)
            assert isinstance(serialized, str)


# =========================================================================
# 9. Infrastructure errors
# =========================================================================

class TestInfrastructureErrors:
    @pytest.mark.anyio
    async def test_database_failure_not_silently_converted(self):
        """A database/infrastructure error during generation retrieval should
        propagate as an exception, not be silently swallowed as a validation
        failure."""
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            svc = ApplicationGenerationService()
            original = svc.gen_repo.get_by_id

            async def failing_get(*args, **kwargs):
                raise RuntimeError("Database connection lost")

            with patch.object(
                svc.gen_repo, "get_by_id", side_effect=failing_get
            ):
                with pytest.raises(RuntimeError, match="Database"):
                    await svc.check_generation_readiness(
                        session,
                        ctx["project"].id,
                        ctx["generation"].id,
                    )

    @pytest.mark.anyio
    async def test_database_failure_not_converted_to_valid_false(self):
        """Infrastructure failure should NOT become valid=False."""
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            svc = ApplicationGenerationService()

            async def failing_get(*args, **kwargs):
                raise RuntimeError("DB down")

            with patch.object(
                svc.gen_repo, "get_by_id", side_effect=failing_get
            ):
                # Should raise, not return a ValidationResult
                with pytest.raises(RuntimeError):
                    result = await svc.check_generation_readiness(
                        session,
                        ctx["project"].id,
                        ctx["generation"].id,
                    )
                    # This line should never be reached
                    assert result.valid is not False  # pragma: no cover


# =========================================================================
# 10. Module-level convenience API
# =========================================================================

class TestModuleLevelAPI:
    @pytest.mark.anyio
    async def test_module_level_check_generation_readiness(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            result = await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            assert result.valid is True

    @pytest.mark.anyio
    async def test_module_level_raises_on_missing_generation(self):
        async with async_session_maker() as session:
            ctx = await _seed_full(session)
            with pytest.raises(GenerationNotFoundError):
                await module_level_check_generation_readiness(
                    session, ctx["project"].id, uuid.uuid4()
                )

    @pytest.mark.anyio
    async def test_module_level_running_returns_not_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_full(session)
            service = ApplicationGenerationService()
            gen = await service.start_generation(
                db=session,
                project_id=ctx["project"].id,
                source_plan_id=ctx["plan"].id,
                template_id=ctx["template"].id,
                technology_profile_id=ctx["profile"].id,
                agent_type="test",
                agent_version="v1",
                prompt_version="1",
                provider="mock",
                model="mock",
                input_snapshot={
                    "project": {},
                    "requirements": [],
                    "architecture": {},
                    "project_plan": {},
                    "template": {},
                    "technology_profile": {},
                },
            )
            result = await module_level_check_generation_readiness(
                session, ctx["project"].id, gen.id
            )
            assert result.valid is False

    @pytest.mark.anyio
    async def test_module_level_failed_returns_not_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_full(session)
            service = ApplicationGenerationService()
            gen = await service.start_generation(
                db=session,
                project_id=ctx["project"].id,
                source_plan_id=ctx["plan"].id,
                template_id=ctx["template"].id,
                technology_profile_id=ctx["profile"].id,
                agent_type="test",
                agent_version="v1",
                prompt_version="1",
                provider="mock",
                model="mock",
                input_snapshot={
                    "project": {},
                    "requirements": [],
                    "architecture": {},
                    "project_plan": {},
                    "template": {},
                    "technology_profile": {},
                },
            )
            await service.fail_generation(
                db=session,
                project_id=ctx["project"].id,
                generation_id=gen.id,
                error_code="E",
                error_message="msg",
            )
            result = await module_level_check_generation_readiness(
                session, ctx["project"].id, gen.id
            )
            assert result.valid is False

    @pytest.mark.anyio
    async def test_module_level_service_singleton_equivalence(self):
        """The module-level function should produce the same result as calling
        the service method directly."""
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            r_module = await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            r_service = await application_generation_service.check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )
            assert r_module.as_dict() == r_service.as_dict()


# =========================================================================
# 11. Multiple concurrent generations in same project
# =========================================================================

class TestConcurrentGenerations:
    @pytest.mark.anyio
    async def test_two_generated_both_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_full(session)
            service = ApplicationGenerationService()
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            gen1 = await service.start_generation(
                db=session,
                project_id=ctx["project"].id,
                source_plan_id=ctx["plan"].id,
                template_id=ctx["template"].id,
                technology_profile_id=ctx["profile"].id,
                agent_type="test",
                agent_version="v1",
                prompt_version="1",
                provider="mock",
                model="mock",
                input_snapshot={
                    "project": {},
                    "requirements": [],
                    "architecture": {},
                    "project_plan": {},
                    "template": {},
                    "technology_profile": {},
                },
            )
            await service.complete_generation(
                db=session,
                project_id=ctx["project"].id,
                generation_id=gen1.id,
                specification=spec,
            )
            gen2 = await service.start_generation(
                db=session,
                project_id=ctx["project"].id,
                source_plan_id=ctx["plan"].id,
                template_id=ctx["template"].id,
                technology_profile_id=ctx["profile"].id,
                agent_type="test",
                agent_version="v1",
                prompt_version="1",
                provider="mock",
                model="mock",
                input_snapshot={
                    "project": {},
                    "requirements": [],
                    "architecture": {},
                    "project_plan": {},
                    "template": {},
                    "technology_profile": {},
                },
            )
            await service.complete_generation(
                db=session,
                project_id=ctx["project"].id,
                generation_id=gen2.id,
                specification=spec,
            )
            await session.commit()
            r1 = await module_level_check_generation_readiness(
                session, ctx["project"].id, gen1.id
            )
            r2 = await module_level_check_generation_readiness(
                session, ctx["project"].id, gen2.id
            )
            assert r1.valid is True
            assert r2.valid is True

    @pytest.mark.anyio
    async def test_one_generated_one_failed_only_generated_ready(self):
        async with async_session_maker() as session:
            ctx = await _seed_full(session)
            service = ApplicationGenerationService()
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            gen_ok = await service.start_generation(
                db=session,
                project_id=ctx["project"].id,
                source_plan_id=ctx["plan"].id,
                template_id=ctx["template"].id,
                technology_profile_id=ctx["profile"].id,
                agent_type="test",
                agent_version="v1",
                prompt_version="1",
                provider="mock",
                model="mock",
                input_snapshot={
                    "project": {},
                    "requirements": [],
                    "architecture": {},
                    "project_plan": {},
                    "template": {},
                    "technology_profile": {},
                },
            )
            await service.complete_generation(
                db=session,
                project_id=ctx["project"].id,
                generation_id=gen_ok.id,
                specification=spec,
            )
            gen_fail = await service.start_generation(
                db=session,
                project_id=ctx["project"].id,
                source_plan_id=ctx["plan"].id,
                template_id=ctx["template"].id,
                technology_profile_id=ctx["profile"].id,
                agent_type="test",
                agent_version="v1",
                prompt_version="1",
                provider="mock",
                model="mock",
                input_snapshot={
                    "project": {},
                    "requirements": [],
                    "architecture": {},
                    "project_plan": {},
                    "template": {},
                    "technology_profile": {},
                },
            )
            await service.fail_generation(
                db=session,
                project_id=ctx["project"].id,
                generation_id=gen_fail.id,
                error_code="E",
                error_message="oops",
            )
            await session.commit()
            r_ok = await module_level_check_generation_readiness(
                session, ctx["project"].id, gen_ok.id
            )
            r_fail = await module_level_check_generation_readiness(
                session, ctx["project"].id, gen_fail.id
            )
            assert r_ok.valid is True
            assert r_fail.valid is False


# =========================================================================
# 12. Source entity unchanged after readiness
# =========================================================================

class TestSourceEntityUnchanged:
    @pytest.mark.anyio
    async def test_architecture_unchanged_after_readiness(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            arch = ctx["arch"]
            before_status = arch.status
            before_version = arch.version

            await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )

            svc = ApplicationGenerationService()
            reloaded = await svc.architecture_repo.get_by_id(
                session, ctx["project"].id, arch.id
            )
            assert reloaded.status == before_status
            assert reloaded.version == before_version

    @pytest.mark.anyio
    async def test_requirements_unchanged_after_readiness(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            reqs = ctx["requirements"]
            before_statuses = {r.id: r.status for r in reqs}

            await module_level_check_generation_readiness(
                session, ctx["project"].id, ctx["generation"].id
            )

            for r in reqs:
                reloaded = await session.get(type(r), r.id)
                assert reloaded.status == before_statuses[r.id]
