"""
Sprint 5.4B — Persisted Generation Validation Test Suite.

Tests the deterministic, read-only validation of persisted GENERATION
records: ``validate_persisted_generation`` loads the generation, rebuilds
the source context authoritatively from persisted provenance IDs, reconciles
the specification's embedded provenance against that authority, and runs the
Sprint 5.4A semantic validator.

Out of scope: REST endpoints, filesystem, scaffolding, Gemini, DB mutation
during validation.

Covers:
   1.  Retrieval (valid load, nonexistent, foreign-project no-leak, GENERATED
       without specification).
   2.  Status eligibility (RUNNING/FAILED/FAILED-with-spec rejected,
       GENERATED-only).
   3.  Provenance reconciliation (plan id/version, template code/version,
       profile code/version mismatches, missing provenance).
   4.  Authoritative source drift protection (newer sources do not replace
       pinned sources, approval status changes of newer sources ignored).
   5.  Tampering detection (fabricated traceability refs, wrong provenance,
       unsafe free text, ecosystem/language incompatibility).
   6.  Corruption handling (malformed non-dict, structurally invalid spec,
       secrets in config).
   7.  Read-only guarantee (no mutation of generation record, no mutation of
       source records, no new rows, timestamps unchanged).
   8.  Determinism (identical state yields identical result, deterministic
       error ordering).
"""
import copy
import uuid
from typing import Dict, Any, List, Optional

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
    validate_persisted_generation,
)


# =========================================================================
# Helpers — deterministic seed builders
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


def _arch(project_id: uuid.UUID, user_id: uuid.UUID, version: int = 1) -> Architecture:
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


def _task(plan_id: uuid.UUID, code: str, order_index: int = 1) -> ProjectTask:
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
# Full context seed (returns every object needed for a canonical run)
# ---------------------------------------------------------------------------

async def _seed_full(
    session: AsyncSession,
    suffix: str = "",
    template_configuration: Optional[Dict[str, Any]] = None,
    profile_configuration: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Seed a complete, canonical generation context and commit.

    Returns a dict containing every seeded object for easy access in tests.
    """
    user = _user(suffix)
    org = _org(suffix)
    session.add(user)
    session.add(org)
    await session.flush()

    project = _project(org.id, suffix)
    session.add(project)
    await session.flush()

    # Requirements
    reqs = []
    for code in ["FR-001", "FR-002", "FR-003", "NFR-001"]:
        r = _req(project.id, code)
        session.add(r)
        reqs.append(r)
    await session.flush()

    # Architecture + sub-objects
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

    # Plan + tasks
    plan = _plan(project.id, arch.id, arch.version, user.id, version=1)
    session.add(plan)
    await session.flush()
    tasks = []
    for i, code in enumerate(["TASK-001", "TASK-002", "TASK-003"], start=1):
        t = _task(plan.id, code, order_index=i)
        session.add(t)
        tasks.append(t)
    await session.flush()

    # Template + profile (use suffix to avoid unique constraint violations)
    tpl_code = f"generic-backend-app-{suffix}" if suffix else "generic-backend-app"
    prof_code = f"python-web-stack-{suffix}" if suffix else "python-web-stack"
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
# Spec builders
# ---------------------------------------------------------------------------

def _canonical_persisted_spec(
    plan: ProjectPlan,
    template: ApplicationTemplate,
    profile: TechnologyProfile,
) -> Dict[str, Any]:
    """Canonical spec dict aligned to the seeded context.

    The ``project_plan_provenance.project_plan_id`` uses the real UUID string
    and the ``project_plan_version`` uses ``str(plan.version)`` so the
    persisted validation provenance check passes.
    """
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
                "description": "Core requirement processing and validation logic.",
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
                "description": "Persistence layer for requirements and validation results.",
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
                "description": "Application entry point wiring routes and middleware.",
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
                "description": "Requirement validation business logic.",
                "module_code": "core",
                "language": "python",
                "purpose": "Validates and processes requirements.",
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
                "description": "Requirement data model definition.",
                "module_code": "data",
                "language": "python",
                "purpose": "Defines the requirement entity structure.",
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
                "description": "Validation result data model definition.",
                "module_code": "data",
                "language": "python",
                "purpose": "Defines the validation result entity structure.",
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
                "description": "Application configuration settings.",
                "module_code": "core",
                "language": "python",
                "purpose": "Centralizes application configuration.",
            },
            {
                "code": "app_tests",
                "path": "tests/test_core.py",
                "artifact_type": "TEST",
                "description": "Core business logic tests.",
                "module_code": "core",
                "language": "python",
                "purpose": "Validates core requirement processing behavior.",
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
            {"name": "fastapi", "version_constraint": ">=0.100.0", "ecosystem": "pypi"},
            {"name": "pydantic", "version_constraint": ">=2.0", "ecosystem": "pypi"},
            {"name": "sqlalchemy", "version_constraint": ">=2.0", "ecosystem": "pypi"},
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
            "project": {}, "requirements": [], "architecture": {},
            "project_plan": {}, "template": {}, "technology_profile": {},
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
        "specification": copy.deepcopy(gen.specification) if gen.specification else None,
        "completed_at": gen.completed_at,
        "created_at": gen.created_at,
    }


async def _count_table(session: AsyncSession, model) -> int:
    result = await session.execute(select(func.count()).select_from(model))
    return result.scalar_one()


# =========================================================================
# 1. Retrieval
# =========================================================================

class TestRetrieval:
    @pytest.mark.anyio
    async def test_valid_generated_record_loads(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            result = await validate_persisted_generation(
                session, ctx["project"].id, ctx["generation"].id
            )
            assert result.valid is True
            assert result.errors == ()

    @pytest.mark.anyio
    async def test_nonexistent_generation_raises(self):
        async with async_session_maker() as session:
            ctx = await _seed_full(session)
            with pytest.raises(GenerationNotFoundError):
                await validate_persisted_generation(
                    session, ctx["project"].id, uuid.uuid4()
                )

    @pytest.mark.anyio
    async def test_foreign_project_generation_raises_not_found(self):
        async with async_session_maker() as session:
            ctx_a = await _seed_and_persist(session, "A")
            # Use different template/profile codes so unique constraints don't clash
            ctx_b = await _seed_full(session, "B")
            with pytest.raises(GenerationNotFoundError):
                await validate_persisted_generation(
                    session, ctx_b["project"].id, ctx_a["generation"].id
                )

    @pytest.mark.anyio
    async def test_generated_without_specification_raises(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            ctx["generation"].specification = None
            session.add(ctx["generation"])
            await session.flush()
            await session.commit()
            with pytest.raises(GenerationSpecificationInvalidError) as exc_info:
                await validate_persisted_generation(
                    session, ctx["project"].id, ctx["generation"].id
                )
            assert "no persisted specification" in str(exc_info.value)


# =========================================================================
# 2. Status eligibility
# =========================================================================

class TestStatusEligibility:
    @pytest.mark.anyio
    async def test_running_record_rejected(self):
        async with async_session_maker() as session:
            ctx = await _seed_full(session)
            service = ApplicationGenerationService()
            gen = await service.start_generation(
                db=session,
                project_id=ctx["project"].id,
                source_plan_id=ctx["plan"].id,
                template_id=ctx["template"].id,
                technology_profile_id=ctx["profile"].id,
                agent_type="test", agent_version="v1", prompt_version="1",
                provider="mock", model="mock",
                input_snapshot={"project": {}, "requirements": [], "architecture": {},
                                "project_plan": {}, "template": {}, "technology_profile": {}},
            )
            with pytest.raises(GenerationNotEligibleError) as exc_info:
                await validate_persisted_generation(
                    session, ctx["project"].id, gen.id
                )
            assert "RUNNING" in str(exc_info.value)

    @pytest.mark.anyio
    async def test_failed_without_spec_rejected(self):
        async with async_session_maker() as session:
            ctx = await _seed_full(session)
            service = ApplicationGenerationService()
            gen = await service.start_generation(
                db=session,
                project_id=ctx["project"].id,
                source_plan_id=ctx["plan"].id,
                template_id=ctx["template"].id,
                technology_profile_id=ctx["profile"].id,
                agent_type="test", agent_version="v1", prompt_version="1",
                provider="mock", model="mock",
                input_snapshot={"project": {}, "requirements": [], "architecture": {},
                                "project_plan": {}, "template": {}, "technology_profile": {}},
            )
            await service.fail_generation(
                db=session, project_id=ctx["project"].id,
                generation_id=gen.id, error_code="E", error_message="msg",
            )
            with pytest.raises(GenerationNotEligibleError) as exc_info:
                await validate_persisted_generation(
                    session, ctx["project"].id, gen.id
                )
            assert "FAILED" in str(exc_info.value)

    @pytest.mark.anyio
    async def test_failed_with_spec_rejected_before_parse(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            # Tamper status to FAILED directly (simulating corruption)
            ctx["generation"].status = "FAILED"
            session.add(ctx["generation"])
            await session.flush()
            await session.commit()
            with pytest.raises(GenerationNotEligibleError) as exc_info:
                await validate_persisted_generation(
                    session, ctx["project"].id, ctx["generation"].id
                )
            assert "FAILED" in str(exc_info.value)

    @pytest.mark.anyio
    async def test_generated_with_spec_validates(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            result = await validate_persisted_generation(
                session, ctx["project"].id, ctx["generation"].id
            )
            assert result.valid is True


# =========================================================================
# 3. Provenance reconciliation
# =========================================================================

class TestProvenanceReconciliation:
    @pytest.mark.anyio
    async def test_valid_provenance_passes(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            result = await validate_persisted_generation(
                session, ctx["project"].id, ctx["generation"].id
            )
            assert result.valid is True

    @pytest.mark.anyio
    async def test_plan_id_mismatch_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["project_plan_provenance"]["project_plan_id"] = str(uuid.uuid4())
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("project plan provenance" in e.lower()
                           for e in result.errors)

    @pytest.mark.anyio
    async def test_plan_version_mismatch_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["project_plan_provenance"]["project_plan_version"] = "999"
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("version does not match" in e
                           for e in result.errors)

    @pytest.mark.anyio
    async def test_template_code_mismatch_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["template_provenance"]["template_code"] = "wrong-template"
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("template provenance" in e.lower()
                           for e in result.errors)

    @pytest.mark.anyio
    async def test_template_version_mismatch_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["template_provenance"]["template_version"] = "9.9"
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("template" in e.lower() and "version" in e.lower()
                           for e in result.errors)

    @pytest.mark.anyio
    async def test_profile_code_mismatch_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["technology_profile_provenance"]["technology_profile_code"] = "wrong"
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("technology profile provenance" in e.lower()
                           for e in result.errors)

    @pytest.mark.anyio
    async def test_profile_version_mismatch_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["technology_profile_provenance"]["technology_profile_version"] = "9.9"
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("technology profile" in e.lower()
                           and "version" in e.lower()
                           for e in result.errors)

    @pytest.mark.anyio
    async def test_missing_plan_provenance_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["project_plan_provenance"] = None
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("no project plan provenance" in e.lower()
                           for e in result.errors)

    @pytest.mark.anyio
    async def test_missing_template_provenance_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["template_provenance"] = None
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("no template provenance" in e.lower()
                           for e in result.errors)


# =========================================================================
# 4. Authoritative source drift protection
# =========================================================================

class TestSourceDriftProtection:
    @pytest.mark.anyio
    async def test_newer_plan_does_not_replace_pinned(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            arch = ctx["arch"]
            user = ctx["user"]
            project = ctx["project"]
            # Create a v2 plan in the same project (same architecture)
            plan_v2 = _plan(project.id, arch.id, arch.version, user.id,
                            version=2, status="APPROVED")
            session.add(plan_v2)
            await session.flush()
            # Create tasks for v2 so the plan is complete
            for i, code in enumerate(["TASK-101", "TASK-102"], start=1):
                session.add(_task(plan_v2.id, code, order_index=i))
            await session.flush()
            await session.commit()
            # Validation still uses pinned v1
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is True

    @pytest.mark.anyio
    async def test_newer_template_does_not_replace_pinned(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            tpl_v2 = _template("generic-backend-app", "2.0", "ACTIVE")
            session.add(tpl_v2)
            await session.flush()
            await session.commit()
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is True

    @pytest.mark.anyio
    async def test_newer_profile_does_not_replace_pinned(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            prof_v2 = _profile("python-web-stack", "2.0", "ACTIVE")
            session.add(prof_v2)
            await session.flush()
            await session.commit()
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is True

    @pytest.mark.anyio
    async def test_approval_status_change_of_newer_plan_ignored(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            arch = ctx["arch"]
            user = ctx["user"]
            project = ctx["project"]
            # Create a v2 plan that is DRAFT
            plan_v2 = _plan(project.id, arch.id, arch.version, user.id,
                            version=2, status="DRAFT")
            session.add(plan_v2)
            await session.flush()
            await session.commit()
            # Still valid: v1 plan is pinned
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is True


# =========================================================================
# 5. Tampering detection (semantic-level)
# =========================================================================

class TestTamperingDetection:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "req_code",
        ["FR-999", "NFR-999"],
    )
    async def test_fabricated_requirement_detected(self, req_code):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["traceability"]["requirement_codes"].append(req_code)
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any(req_code in e for e in result.errors)

    @pytest.mark.anyio
    async def test_fabricated_component_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["traceability"]["architecture_component_codes"].append(
                "CMP-999"
            )
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("CMP-999" in e for e in result.errors)

    @pytest.mark.anyio
    async def test_fabricated_api_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["traceability"]["architecture_api_codes"].append("API-999")
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("API-999" in e for e in result.errors)

    @pytest.mark.anyio
    async def test_fabricated_entity_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["traceability"]["architecture_data_entity_codes"].append(
                "ENT-999"
            )
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("ENT-999" in e for e in result.errors)

    @pytest.mark.anyio
    async def test_fabricated_task_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["traceability"]["task_codes"].append("TASK-999")
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("TASK-999" in e for e in result.errors)

    @pytest.mark.anyio
    async def test_wrong_plan_version_in_semantic_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            # Keep provenance IDs correct, but bump the version to mismatch
            # the plan_ctx.version that the semantic validator sees.
            spec["project_plan_provenance"]["project_plan_version"] = "999"
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                # At least the provenance reconciliation should flag it
                assert any("version does not match" in e
                           for e in result.errors)

    @pytest.mark.anyio
    async def test_wrong_template_provenance_semantic_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["template_provenance"]["template_code"] = "nonexistent-tpl"
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False

    @pytest.mark.anyio
    async def test_secret_in_free_text_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["application"]["description"] = "the api_key=SUPER_SECRET_123"
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("secret" in e.lower() for e in result.errors)
                # Ensure the actual secret is not leaked in error messages
                assert "SUPER_SECRET_123" not in " ".join(result.errors)

    @pytest.mark.anyio
    async def test_unsupported_ecosystem_detected(self):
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
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("ecosystem" in e.lower() for e in result.errors)

    @pytest.mark.anyio
    async def test_unsupported_language_detected(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(
                session,
                profile_configuration={"languages": ["python"]},
            )
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["artifacts"][0]["language"] = "javascript"
            await _tamper_spec(session, ctx["generation"], spec)
            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                assert any("javascript" in e for e in result.errors)


# =========================================================================
# 6. Corruption handling
# =========================================================================

class TestCorruptionHandling:
    @pytest.mark.anyio
    async def test_non_dict_spec_raises_invalid(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            ctx["generation"].specification = "not a dict"
            session.add(ctx["generation"])
            await session.flush()
            await session.commit()
            with pytest.raises(GenerationSpecificationInvalidError) as exc:
                await validate_persisted_generation(
                    session, ctx["project"].id, ctx["generation"].id
                )
            msg = str(exc.value)
            assert "ValidationError" in msg
            # Must not leak the corrupted content
            assert "not a dict" not in msg

    @pytest.mark.anyio
    async def test_duplicate_modules_structural_failure(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["modules"].append({
                "code": "core",
                "name": "Duplicate Core",
            })
            await _tamper_spec(session, ctx["generation"], spec)
            with pytest.raises(GenerationSpecificationInvalidError) as exc:
                await validate_persisted_generation(
                    session, ctx["project"].id, ctx["generation"].id
                )
            msg = str(exc.value)
            assert "ValidationError" in msg or "GenerationSpecificationError" in msg

    @pytest.mark.anyio
    async def test_dependency_cycle_structural_failure(self):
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
                        {"source_artifact_code": "artifact_a",
                         "target_artifact_code": "artifact_b",
                         "dependency_type": "IMPORT"},
                    ],
                },
                {
                    "code": "artifact_b",
                    "path": "cycle/b.py",
                    "artifact_type": "SOURCE",
                    "module_code": "core",
                    "language": "python",
                    "dependencies": [
                        {"source_artifact_code": "artifact_b",
                         "target_artifact_code": "artifact_a",
                         "dependency_type": "IMPORT"},
                    ],
                },
            ]
            await _tamper_spec(session, ctx["generation"], spec)
            with pytest.raises(GenerationSpecificationInvalidError) as exc:
                await validate_persisted_generation(
                    session, ctx["project"].id, ctx["generation"].id
                )
            msg = str(exc.value)
            assert "ValidationError" in msg or "GenerationSpecificationError" in msg

    @pytest.mark.anyio
    async def test_unsafe_path_structural_failure(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["artifacts"][0]["path"] = "core/../escape.py"
            await _tamper_spec(session, ctx["generation"], spec)
            with pytest.raises(GenerationSpecificationInvalidError) as exc:
                await validate_persisted_generation(
                    session, ctx["project"].id, ctx["generation"].id
                )
            # Must not leak the unsafe path
            assert "escape.py" not in str(exc.value)

    @pytest.mark.anyio
    async def test_secret_in_config_structural_failure(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            spec["artifacts"][0]["configuration"] = {"api_key": "sk-12345"}
            await _tamper_spec(session, ctx["generation"], spec)
            with pytest.raises(GenerationSpecificationInvalidError) as exc:
                await validate_persisted_generation(
                    session, ctx["project"].id, ctx["generation"].id
                )
            # Must not leak the secret
            assert "sk-12345" not in str(exc.value)

    @pytest.mark.anyio
    async def test_message_does_not_leak_corrupted_content(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            giant_garbage = {"x": "y" * 5000}
            ctx["generation"].specification = giant_garbage
            session.add(ctx["generation"])
            await session.flush()
            await session.commit()
            with pytest.raises(GenerationSpecificationInvalidError) as exc:
                await validate_persisted_generation(
                    session, ctx["project"].id, ctx["generation"].id
                )
            msg = str(exc.value)
            assert "y" * 500 not in msg
            assert len(msg) < 500


# =========================================================================
# 7. Read-only guarantee
# =========================================================================

class TestReadOnly:
    @pytest.mark.anyio
    async def test_validation_does_not_mutate_generation_record(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            before = await _snapshot_generation(
                session, ctx["project"].id, ctx["generation"].id
            )
            await validate_persisted_generation(
                session, ctx["project"].id, ctx["generation"].id
            )
            after = await _snapshot_generation(
                session, ctx["project"].id, ctx["generation"].id
            )
            assert before == after

    @pytest.mark.anyio
    async def test_validation_creates_no_new_generation_rows(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            count_before = await _count_table(
                session, ApplicationGeneration
            )
            await validate_persisted_generation(
                session, ctx["project"].id, ctx["generation"].id
            )
            count_after = await _count_table(
                session, ApplicationGeneration
            )
            assert count_before == count_after

    @pytest.mark.anyio
    async def test_validation_does_not_mutate_source_plan(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            plan = ctx["plan"]
            before_status = plan.status
            before_version = plan.version

            await validate_persisted_generation(
                session, ctx["project"].id, ctx["generation"].id
            )

            # Re-read to confirm unchanged
            svc = ApplicationGenerationService()
            reloaded = await svc.plan_repo.get_plan_by_id(
                session, ctx["project"].id, plan.id
            )
            assert reloaded.status == before_status
            assert reloaded.version == before_version

    @pytest.mark.anyio
    async def test_validation_does_not_mutate_template(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            tpl = ctx["template"]
            before_status = tpl.status
            before_version = tpl.version

            await validate_persisted_generation(
                session, ctx["project"].id, ctx["generation"].id
            )

            svc = ApplicationGenerationService()
            reloaded = await svc.template_repo.get_by_id(session, tpl.id)
            assert reloaded.status == before_status
            assert reloaded.version == before_version


# =========================================================================
# 8. Determinism
# =========================================================================

class TestDeterminism:
    @pytest.mark.anyio
    async def test_same_state_yields_same_result(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            r1 = await validate_persisted_generation(
                session, ctx["project"].id, ctx["generation"].id
            )
            async with async_session_maker() as fresh:
                r2 = await validate_persisted_generation(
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
                r1 = await validate_persisted_generation(
                    f1, ctx["project"].id, ctx["generation"].id
                )
            async with async_session_maker() as f2:
                r2 = await validate_persisted_generation(
                    f2, ctx["project"].id, ctx["generation"].id
                )
            assert r1.as_dict() == r2.as_dict()

    @pytest.mark.anyio
    async def test_multiple_provenance_errors_ordered_plan_template_profile(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            spec = _canonical_persisted_spec(
                ctx["plan"], ctx["template"], ctx["profile"]
            )
            # Mismatch all three provenance types
            spec["project_plan_provenance"]["project_plan_id"] = str(uuid.uuid4())
            spec["template_provenance"]["template_code"] = "wrong-tpl"
            spec["technology_profile_provenance"]["technology_profile_code"] = "wrong-prof"
            await _tamper_spec(session, ctx["generation"], spec)

            async with async_session_maker() as fresh:
                result = await validate_persisted_generation(
                    fresh, ctx["project"].id, ctx["generation"].id
                )
                assert result.valid is False
                # Find the indexes of the three provenance errors
                errors = result.errors
                plan_idx = next(
                    i for i, e in enumerate(errors)
                    if "project plan provenance" in e.lower()
                )
                tpl_idx = next(
                    i for i, e in enumerate(errors)
                    if "template provenance" in e.lower()
                )
                prof_idx = next(
                    i for i, e in enumerate(errors)
                    if "technology profile provenance" in e.lower()
                )
                assert plan_idx < tpl_idx < prof_idx


# =========================================================================
# Module-level convenience function
# =========================================================================

class TestModuleLevelFunction:
    @pytest.mark.anyio
    async def test_module_level_function_works(self):
        async with async_session_maker() as session:
            ctx = await _seed_and_persist(session)
            result = await validate_persisted_generation(
                session, ctx["project"].id, ctx["generation"].id
            )
            assert result.valid is True
