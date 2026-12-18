"""
Sprint 4.3B — ProjectPlanningService Test Suite.

Tests the service layer for project plan generation lifecycle:
  prerequisite gating, snapshot construction, AI invocation,
  generation audit, error handling.

All tests use MockProvider. No real Gemini API calls are made.
"""
import uuid
import json
import pytest
from datetime import datetime, timezone
from sqlalchemy import select
from app.db.session import async_session_maker
from app.models.user import User
from app.models.organization import Organization
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.architecture import (
    Architecture,
    ArchitectureComponent,
    ArchitectureDataEntity,
    ArchitectureApi,
    ArchitectureDecision,
    ComponentRelationship,
)
from app.models.plan import ProjectPlanGeneration
from app.services.plan import ProjectPlanningService, get_llm_provider
from app.core.config import settings


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _user(suffix=""):
    return User(
        id=uuid.uuid4(),
        name=f"User{suffix}",
        email=f"user{suffix}@test.com",
        password_hash="hash",
        is_active=True,
    )


def _org(suffix=""):
    return Organization(id=uuid.uuid4(), name=f"Org{suffix}")


def _project(org_id, suffix=""):
    return Project(
        id=uuid.uuid4(),
        name=f"Project{suffix}",
        description="A test project for planning",
        disaster_type="flood",
        organization_id=org_id,
    )


def _approved_req(project_id, code="FR-001"):
    return Requirement(
        id=uuid.uuid4(),
        project_id=project_id,
        requirement_code=code,
        title=f"Requirement {code}",
        description=f"Detailed description for {code}",
        requirement_type="FUNCTIONAL",
        priority="HIGH",
        source="AI_GENERATED",
        status="APPROVED",
    )


def _draft_req(project_id, code="FR-002"):
    return Requirement(
        id=uuid.uuid4(),
        project_id=project_id,
        requirement_code=code,
        title=f"Draft Requirement {code}",
        description=f"Draft description for {code}",
        requirement_type="FUNCTIONAL",
        priority="MEDIUM",
        source="AI_GENERATED",
        status="DRAFT",
    )


def _rejected_req(project_id, code="FR-003"):
    return Requirement(
        id=uuid.uuid4(),
        project_id=project_id,
        requirement_code=code,
        title=f"Rejected Requirement {code}",
        description=f"Rejected description for {code}",
        requirement_type="FUNCTIONAL",
        priority="LOW",
        source="AI_GENERATED",
        status="REJECTED",
    )


def _approved_arch(project_id, user_id, version=1):
    return Architecture(
        id=uuid.uuid4(),
        project_id=project_id,
        version=version,
        title="Approved Architecture",
        architecture_style="MODULAR_MONOLITH",
        description="Modular monolith for disaster response",
        status="APPROVED",
        source="AI_GENERATED",
        created_by=user_id,
    )


def _draft_arch(project_id, user_id, version=2):
    return Architecture(
        id=uuid.uuid4(),
        project_id=project_id,
        version=version,
        title="Draft Architecture",
        architecture_style="MICROSERVICES",
        description="Draft microservices proposal",
        status="DRAFT",
        source="AI_GENERATED",
        created_by=user_id,
    )


def _rejected_arch(project_id, user_id, version=3):
    return Architecture(
        id=uuid.uuid4(),
        project_id=project_id,
        version=version,
        title="Rejected Architecture",
        architecture_style="LAYERED",
        description="Rejected layered proposal",
        status="REJECTED",
        source="AI_GENERATED",
        created_by=user_id,
    )


def _arch_component(architecture_id, code="CMP-001"):
    return ArchitectureComponent(
        id=uuid.uuid4(),
        architecture_id=architecture_id,
        component_code=code,
        name=f"Component {code}",
        component_type="SERVICE",
        description=f"Component {code} description",
        responsibilities=["Auth", "Routing"],
        technology="Python",
        source="AI_GENERATED",
    )


def _arch_data_entity(architecture_id, code="ENT-001"):
    return ArchitectureDataEntity(
        id=uuid.uuid4(),
        architecture_id=architecture_id,
        entity_code=code,
        name=f"Entity {code}",
        description=f"Entity {code} description",
        attributes={"id": "UUID", "name": "String"},
        source="AI_GENERATED",
    )


def _arch_api(architecture_id, code="API-001"):
    return ArchitectureApi(
        id=uuid.uuid4(),
        architecture_id=architecture_id,
        api_code=code,
        name=f"API {code}",
        method="POST",
        path="/api/v1/test",
        description=f"API {code} description",
        request_schema={"body": "object"},
        response_schema={"id": "string"},
        authentication_required=True,
        source="AI_GENERATED",
    )


def _arch_decision(architecture_id, code="ADR-001"):
    return ArchitectureDecision(
        id=uuid.uuid4(),
        architecture_id=architecture_id,
        decision_code=code,
        title=f"Decision {code}",
        context="Scaling context",
        decision="Use modular monolith",
        rationale="Simplicity",
        alternatives="Microservices",
        consequences="Faster initial delivery",
        source="AI_GENERATED",
    )


async def _seed_full_context(org_id, user_id):
    """Seed a project with approved requirements and an approved architecture
    including components, entities, APIs, decisions.
    Returns (project, reqs, arch).
    """
    project = _project(org_id, suffix=str(uuid.uuid4().hex[:6]))
    req1 = _approved_req(project.id, "FR-001")
    req2 = _approved_req(project.id, "FR-002")
    draft = _draft_req(project.id, "FR-004")
    arch = _approved_arch(project.id, user_id)
    return project, [req1, req2, draft], arch


# ---------------------------------------------------------------------------
# Test 1 — Generation fails when no approved requirement exists
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_generation_fails_with_no_approved_requirements():
    """Planning generation must raise when no APPROVED requirements exist."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        user = _user("nreq1")
        org = _org("nreq1")
        session.add(user)
        session.add(org)
        await session.flush()

        project = _project(org.id, "nreq1")
        session.add(project)
        await session.flush()

        arch = _approved_arch(project.id, user.id)
        session.add(arch)
        await session.commit()

        with pytest.raises(ValueError, match="approved requirement"):
            await svc.generate_project_plan(
                db=session,
                project_id=project.id,
                user_request="Build it",
                user_id=user.id,
            )


# ---------------------------------------------------------------------------
# Test 2 — Generation fails when no approved architecture exists
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_generation_fails_with_no_approved_architecture():
    """Planning generation must raise when no APPROVED architecture exists."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        user = _user("narch1")
        org = _org("narch1")
        session.add(user)
        session.add(org)
        await session.flush()

        project = _project(org.id, "narch1")
        session.add(project)
        await session.flush()

        req = _approved_req(project.id)
        session.add(req)
        await session.commit()

        with pytest.raises(ValueError, match="approved architecture"):
            await svc.generate_project_plan(
                db=session,
                project_id=project.id,
                user_request="Build it",
                user_id=user.id,
            )


# ---------------------------------------------------------------------------
# Test 3 — Draft requirements are ignored
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_draft_requirements_ignored():
    """Only APPROVED requirements should be used. Draft requirements are ignored."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        user = _user("draft1")
        org = _org("draft1")
        session.add(user)
        session.add(org)
        await session.flush()

        project = _project(org.id, "draft1")
        session.add(project)
        await session.flush()

        draft_only = _draft_req(project.id, "FR-010")
        session.add(draft_only)
        arch = _approved_arch(project.id, user.id)
        session.add(arch)
        await session.commit()

        with pytest.raises(ValueError, match="approved requirement"):
            await svc.generate_project_plan(
                db=session,
                project_id=project.id,
                user_request="Build it",
                user_id=user.id,
            )


# ---------------------------------------------------------------------------
# Test 4 — Rejected requirements are ignored
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_rejected_requirements_ignored():
    """Rejected requirements must not satisfy the prerequisite gate."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        user = _user("rej1")
        org = _org("rej1")
        session.add(user)
        session.add(org)
        await session.flush()

        project = _project(org.id, "rej1")
        session.add(project)
        await session.flush()

        rejected = _rejected_req(project.id, "FR-020")
        session.add(rejected)
        arch = _approved_arch(project.id, user.id)
        session.add(arch)
        await session.commit()

        with pytest.raises(ValueError, match="approved requirement"):
            await svc.generate_project_plan(
                db=session,
                project_id=project.id,
                user_request="Build it",
                user_id=user.id,
            )


# ---------------------------------------------------------------------------
# Test 5 — Draft architecture is not accepted as the source
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_draft_architecture_rejected():
    """A draft architecture must not satisfy the prerequisite gate."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        user = _user("darch1")
        org = _org("darch1")
        session.add(user)
        session.add(org)
        await session.flush()

        project = _project(org.id, "darch1")
        session.add(project)
        await session.flush()

        req = _approved_req(project.id)
        draft_a = _draft_arch(project.id, user.id, version=1)
        session.add(req)
        session.add(draft_a)
        await session.commit()

        with pytest.raises(ValueError, match="approved architecture"):
            await svc.generate_project_plan(
                db=session,
                project_id=project.id,
                user_request="Build it",
                user_id=user.id,
            )


# ---------------------------------------------------------------------------
# Test 6 — Rejected architecture is not accepted as the source
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_rejected_architecture_rejected():
    """A rejected architecture must not satisfy the prerequisite gate."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        user = _user("rarch1")
        org = _org("rarch1")
        session.add(user)
        session.add(org)
        await session.flush()

        project = _project(org.id, "rarch1")
        session.add(project)
        await session.flush()

        req = _approved_req(project.id)
        rej_a = _rejected_arch(project.id, user.id, version=1)
        session.add(req)
        session.add(rej_a)
        await session.commit()

        with pytest.raises(ValueError, match="approved architecture"):
            await svc.generate_project_plan(
                db=session,
                project_id=project.id,
                user_request="Build it",
                user_id=user.id,
            )


# ---------------------------------------------------------------------------
# Test 7 — MockProvider successfully generates a ProjectPlanningResult
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_mock_provider_generates_planning_result():
    """Successful generation returns a result with correct status and planning_result."""
    original_provider = settings.LLM_PROVIDER
    settings.LLM_PROVIDER = "mock"
    try:
        svc = ProjectPlanningService()
        async with async_session_maker() as session:
            user = _user("gen1")
            org = _org("gen1")
            session.add(user)
            session.add(org)
            await session.flush()

            project = _project(org.id, "gen1")
            session.add(project)
            await session.flush()

            req1 = _approved_req(project.id, "FR-001")
            req2 = _approved_req(project.id, "FR-002")
            draft = _draft_req(project.id, "FR-004")
            arch = _approved_arch(project.id, user.id)
            comp = _arch_component(arch.id, "CMP-001")
            ent = _arch_data_entity(arch.id, "ENT-001")
            api = _arch_api(arch.id, "API-001")
            dec = _arch_decision(arch.id, "ADR-001")
            session.add_all([req1, req2, draft, arch, comp, ent, api, dec])
            await session.commit()

            result = await svc.generate_project_plan(
                db=session,
                project_id=project.id,
                user_request="Focus on MVP",
                user_id=user.id,
            )

            assert result["status"] == "GENERATED"
            assert result["generation_id"] is not None
            assert "planning_result" in result
            pr = result["planning_result"]
            assert pr["plan_title"]
            assert len(pr["milestones"]) >= 1
            assert len(pr["tasks"]) >= 1
    finally:
        settings.LLM_PROVIDER = original_provider


# ---------------------------------------------------------------------------
# Test 8 — Successful generation creates a ProjectPlanGeneration record
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_successful_generation_creates_audit_record():
    """Successful generation creates a ProjectPlanGeneration with status=GENERATED."""
    original_provider = settings.LLM_PROVIDER
    settings.LLM_PROVIDER = "mock"
    try:
        svc = ProjectPlanningService()
        async with async_session_maker() as session:
            user = _user("audit1")
            org = _org("audit1")
            session.add(user)
            session.add(org)
            await session.flush()

            project = _project(org.id, "audit1")
            session.add(project)
            await session.flush()

            req1 = _approved_req(project.id, "FR-001")
            arch = _approved_arch(project.id, user.id)
            session.add_all([req1, arch])
            await session.commit()

            result = await svc.generate_project_plan(
                db=session,
                project_id=project.id,
                user_request="Build MVP",
                user_id=user.id,
            )

            gen_id = uuid.UUID(result["generation_id"])
            gen_record = await session.get(ProjectPlanGeneration, gen_id)
            assert gen_record is not None
            assert gen_record.status == "GENERATED"
            assert gen_record.project_id == project.id
            assert gen_record.agent_type == "Project Planner Agent"
            assert gen_record.output_payload is not None
    finally:
        settings.LLM_PROVIDER = original_provider


# ---------------------------------------------------------------------------
# Test 9 — Successful generation stores the input snapshot
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_successful_generation_stores_input_snapshot():
    """Generation record stores both requirement and architecture snapshots."""
    original_provider = settings.LLM_PROVIDER
    settings.LLM_PROVIDER = "mock"
    try:
        svc = ProjectPlanningService()
        async with async_session_maker() as session:
            user = _user("snap1")
            org = _org("snap1")
            session.add(user)
            session.add(org)
            await session.flush()

            project = _project(org.id, "snap1")
            session.add(project)
            await session.flush()

            req1 = _approved_req(project.id, "FR-001")
            req2 = _approved_req(project.id, "FR-002")
            arch = _approved_arch(project.id, user.id)
            comp = _arch_component(arch.id, "CMP-001")
            session.add_all([req1, req2, arch, comp])
            await session.commit()

            result = await svc.generate_project_plan(
                db=session,
                project_id=project.id,
                user_request="Build MVP",
                user_id=user.id,
            )

            gen_id = uuid.UUID(result["generation_id"])
            gen_record = await session.get(ProjectPlanGeneration, gen_id)

            # Verify requirement snapshot stored
            req_snap = gen_record.approved_requirement_snapshot
            assert isinstance(req_snap, list)
            assert len(req_snap) == 2
            codes = {r["requirement_code"] for r in req_snap}
            assert "FR-001" in codes
            assert "FR-002" in codes
            for r in req_snap:
                assert "title" in r
                assert "description" in r
                assert "requirement_type" in r
                assert "priority" in r

            # Verify architecture snapshot stored
            arch_snap = gen_record.approved_architecture_snapshot
            assert isinstance(arch_snap, dict)
            assert arch_snap["version"] == 1
            assert arch_snap["architecture_style"] == "MODULAR_MONOLITH"
            assert len(arch_snap["components"]) >= 1
            assert arch_snap["components"][0]["component_code"] == "CMP-001"

            # Verify input payload stored
            assert gen_record.input_payload["project_name"] == project.name
    finally:
        settings.LLM_PROVIDER = original_provider


# ---------------------------------------------------------------------------
# Test 10 — Successful generation stores the generated output/audit data
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_successful_generation_stores_output_payload():
    """Generation record output_payload contains the full planning result."""
    original_provider = settings.LLM_PROVIDER
    settings.LLM_PROVIDER = "mock"
    try:
        svc = ProjectPlanningService()
        async with async_session_maker() as session:
            user = _user("out1")
            org = _org("out1")
            session.add(user)
            session.add(org)
            await session.flush()

            project = _project(org.id, "out1")
            session.add(project)
            await session.flush()

            req1 = _approved_req(project.id, "FR-001")
            arch = _approved_arch(project.id, user.id)
            session.add_all([req1, arch])
            await session.commit()

            result = await svc.generate_project_plan(
                db=session,
                project_id=project.id,
                user_request="Build MVP",
                user_id=user.id,
            )

            gen_id = uuid.UUID(result["generation_id"])
            gen_record = await session.get(ProjectPlanGeneration, gen_id)

            out = gen_record.output_payload
            assert out is not None
            assert "milestones" in out
            assert "epics" in out
            assert "tasks" in out
            assert "dependencies" in out
            assert "requirement_mappings" in out
            assert "architecture_mappings" in out

            # Verify latency and token metadata stored
            assert gen_record.latency_ms is not None
            assert gen_record.latency_ms >= 0
            assert gen_record.input_tokens is not None
            assert gen_record.output_tokens is not None
            assert gen_record.total_tokens is not None
            assert gen_record.completed_at is not None
    finally:
        settings.LLM_PROVIDER = original_provider


# ---------------------------------------------------------------------------
# Test 11 — Provider failure creates a FAILED generation record
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_provider_failure_creates_failed_generation():
    """When the LLM provider raises, generation record must be marked FAILED."""
    original_provider = settings.LLM_PROVIDER
    settings.LLM_PROVIDER = "mock"
    try:
        svc = ProjectPlanningService()
        async with async_session_maker() as session:
            user = _user("fail1")
            org = _org("fail1")
            session.add(user)
            session.add(org)
            await session.flush()

            project = _project(org.id, "fail1")
            session.add(project)
            await session.flush()

            req1 = _approved_req(project.id, "FR-001")
            arch = _approved_arch(project.id, user.id)
            session.add_all([req1, arch])
            await session.commit()

            # Use "Trigger failure payload" in the user_request to make MockProvider raise
            with pytest.raises(Exception):
                await svc.generate_project_plan(
                    db=session,
                    project_id=project.id,
                    user_request="Trigger failure payload for testing",
                    user_id=user.id,
                )

            # Check that a FAILED generation record was persisted
            result = await session.execute(
                select(ProjectPlanGeneration).filter(
                    ProjectPlanGeneration.project_id == project.id
                )
            )
            gens = result.scalars().all()
            assert len(gens) == 1
            gen = gens[0]
            assert gen.status == "FAILED"
            assert gen.error_code is not None
            assert gen.error_message is not None
            assert gen.latency_ms is not None
            assert gen.completed_at is not None
    finally:
        settings.LLM_PROVIDER = original_provider


# ---------------------------------------------------------------------------
# Test 12 — Provider failure does not create persisted plan artifacts
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_provider_failure_creates_no_plan_artifacts():
    """Failed generation must NOT create ProjectPlan, milestones, or tasks."""
    from app.models.plan import (
        ProjectPlan,
        ProjectMilestone,
        ProjectEpic,
        ProjectTask,
        ProjectTaskDependency,
    )

    original_provider = settings.LLM_PROVIDER
    settings.LLM_PROVIDER = "mock"
    try:
        svc = ProjectPlanningService()
        async with async_session_maker() as session:
            user = _user("fail2")
            org = _org("fail2")
            session.add(user)
            session.add(org)
            await session.flush()

            project = _project(org.id, "fail2")
            session.add(project)
            await session.flush()

            req1 = _approved_req(project.id, "FR-001")
            arch = _approved_arch(project.id, user.id)
            session.add_all([req1, arch])
            await session.commit()

            with pytest.raises(Exception):
                await svc.generate_project_plan(
                    db=session,
                    project_id=project.id,
                    user_request="Trigger failure payload for testing",
                    user_id=user.id,
                )

            plans_result = await session.execute(
                select(ProjectPlan).filter(ProjectPlan.project_id == project.id)
            )
            plans = plans_result.scalars().all()
            milestones_result = await session.execute(
                select(ProjectMilestone)
                .join(ProjectPlan, ProjectMilestone.plan_id == ProjectPlan.id)
                .filter(ProjectPlan.project_id == project.id)
            )
            milestones = milestones_result.scalars().all()
            tasks_result = await session.execute(
                select(ProjectTask)
                .join(ProjectPlan, ProjectTask.plan_id == ProjectPlan.id)
                .filter(ProjectPlan.project_id == project.id)
            )
            tasks = tasks_result.scalars().all()

            assert len(plans) == 0
            assert len(milestones) == 0
            assert len(tasks) == 0
    finally:
        settings.LLM_PROVIDER = original_provider


# ---------------------------------------------------------------------------
# Test 13 — Requirement snapshot is serializable and does not contain secrets
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_requirement_snapshot_no_secrets():
    """Requirement snapshot must be JSON-serializable and must not contain secrets."""
    original_provider = settings.LLM_PROVIDER
    settings.LLM_PROVIDER = "mock"
    try:
        svc = ProjectPlanningService()
        async with async_session_maker() as session:
            user = _user("sec1")
            org = _org("sec1")
            session.add(user)
            session.add(org)
            await session.flush()

            project = _project(org.id, "sec1")
            session.add(project)
            await session.flush()

            req1 = _approved_req(project.id, "FR-001")
            arch = _approved_arch(project.id, user.id)
            session.add_all([req1, arch])
            await session.commit()

            result = await svc.generate_project_plan(
                db=session,
                project_id=project.id,
                user_request="Build MVP",
                user_id=user.id,
            )

            snap = result["requirement_snapshot"]
            # Must be JSON-serializable
            serialized = json.dumps(snap)
            deserialized = json.loads(serialized)
            assert deserialized == snap

            # Must not contain sensitive fields
            for req in snap:
                keys = set(req.keys())
                assert "password" not in keys
                assert "api_key" not in keys
                assert "secret" not in keys
                assert "token" not in keys
                assert "id" in keys
                assert "requirement_code" in keys
    finally:
        settings.LLM_PROVIDER = original_provider


# ---------------------------------------------------------------------------
# Test 14 — Architecture snapshot is serializable and contains traceability codes
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_architecture_snapshot_serializable_with_traceability_codes():
    """Architecture snapshot must be JSON-serializable and include all artifact codes."""
    original_provider = settings.LLM_PROVIDER
    settings.LLM_PROVIDER = "mock"
    try:
        svc = ProjectPlanningService()
        async with async_session_maker() as session:
            user = _user("trace1")
            org = _org("trace1")
            session.add(user)
            session.add(org)
            await session.flush()

            project = _project(org.id, "trace1")
            session.add(project)
            await session.flush()

            req1 = _approved_req(project.id, "FR-001")
            arch = _approved_arch(project.id, user.id)
            comp = _arch_component(arch.id, "CMP-001")
            ent = _arch_data_entity(arch.id, "ENT-001")
            api = _arch_api(arch.id, "API-001")
            dec = _arch_decision(arch.id, "ADR-001")
            comp.requirements.append(req1)
            ent.requirements.append(req1)
            api.requirements.append(req1)
            dec.requirements.append(req1)
            session.add_all([req1, arch, comp, ent, api, dec])
            await session.commit()

            result = await svc.generate_project_plan(
                db=session,
                project_id=project.id,
                user_request="Build MVP",
                user_id=user.id,
            )

            snap = result["architecture_snapshot"]
            # Must be JSON-serializable
            serialized = json.dumps(snap)
            deserialized = json.loads(serialized)
            assert deserialized == snap

            # Must contain traceability codes
            assert "architecture_id" in snap
            assert "version" in snap
            assert snap["version"] == 1
            assert "architecture_style" in snap
            assert "components" in snap
            comp_codes = {c["component_code"] for c in snap["components"]}
            assert "CMP-001" in comp_codes
            assert "data_entities" in snap
            ent_codes = {e["entity_code"] for e in snap["data_entities"]}
            assert "ENT-001" in ent_codes
            assert "apis" in snap
            api_codes = {a["api_code"] for a in snap["apis"]}
            assert "API-001" in api_codes
            assert "architecture_decisions" in snap
            dec_codes = {d["decision_code"] for d in snap["architecture_decisions"]}
            assert "ADR-001" in dec_codes

            # Explicit artifact-to-requirement links must be preserved in the
            # snapshot using the established artifact_code/requirement_code shape.
            assert snap["requirement_mappings"] == [
                {"artifact_code": "CMP-001", "requirement_code": "FR-001"},
                {"artifact_code": "ENT-001", "requirement_code": "FR-001"},
                {"artifact_code": "API-001", "requirement_code": "FR-001"},
                {"artifact_code": "ADR-001", "requirement_code": "FR-001"},
            ]
    finally:
        settings.LLM_PROVIDER = original_provider


# ---------------------------------------------------------------------------
# Test 15 — AI agent is NOT invoked when prerequisites are missing
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_agent_not_invoked_on_prerequisite_failure():
    """When prerequisites fail, the AI agent must NOT be called at all."""
    original_provider = settings.LLM_PROVIDER
    settings.LLM_PROVIDER = "mock"
    try:
        # Track if provider.generate_structured is called
        call_count = 0
        from ai_engine.providers.mock import MockProvider
        original_generate = MockProvider.generate_structured

        async def counting_generate(self_mock, **kwargs):
            nonlocal call_count
            call_count += 1
            return await original_generate(self_mock, **kwargs)

        MockProvider.generate_structured = counting_generate

        try:
            svc = ProjectPlanningService()
            async with async_session_maker() as session:
                user = _user("noinv1")
                org = _org("noinv1")
                session.add(user)
                session.add(org)
                await session.flush()

                project = _project(org.id, "noinv1")
                session.add(project)
                await session.flush()

                # Only draft requirements — no approved ones
                draft = _draft_req(project.id, "FR-010")
                session.add(draft)
                arch = _approved_arch(project.id, user.id)
                session.add(arch)
                await session.commit()

                call_count = 0
                with pytest.raises(ValueError):
                    await svc.generate_project_plan(
                        db=session,
                        project_id=project.id,
                        user_request="Build it",
                        user_id=user.id,
                    )
                assert call_count == 0, (
                    f"AI agent was invoked {call_count} times despite missing prerequisites"
                )
        finally:
            MockProvider.generate_structured = original_generate
    finally:
        settings.LLM_PROVIDER = original_provider


# ---------------------------------------------------------------------------
# Test 16 — Only approved requirements are included in snapshot
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_snapshot_excludes_draft_and_rejected_requirements():
    """Snapshot must only include APPROVED requirements, not DRAFT or REJECTED."""
    original_provider = settings.LLM_PROVIDER
    settings.LLM_PROVIDER = "mock"
    try:
        svc = ProjectPlanningService()
        async with async_session_maker() as session:
            user = _user("filt1")
            org = _org("filt1")
            session.add(user)
            session.add(org)
            await session.flush()

            project = _project(org.id, "filt1")
            session.add(project)
            await session.flush()

            approved = _approved_req(project.id, "FR-001")
            draft = _draft_req(project.id, "FR-002")
            rejected = _rejected_req(project.id, "FR-003")
            arch = _approved_arch(project.id, user.id)
            session.add_all([approved, draft, rejected, arch])
            await session.commit()

            result = await svc.generate_project_plan(
                db=session,
                project_id=project.id,
                user_request="Build MVP",
                user_id=user.id,
            )

            snap_codes = {r["requirement_code"] for r in result["requirement_snapshot"]}
            assert "FR-001" in snap_codes
            assert "FR-002" not in snap_codes
            assert "FR-003" not in snap_codes
            assert len(result["requirement_snapshot"]) == 1
    finally:
        settings.LLM_PROVIDER = original_provider


# ---------------------------------------------------------------------------
# Test 17 — Generation record contains correct agent metadata
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_generation_record_contains_agent_metadata():
    """Generation record should store agent_type, agent_version, prompt_version."""
    original_provider = settings.LLM_PROVIDER
    settings.LLM_PROVIDER = "mock"
    try:
        svc = ProjectPlanningService()
        async with async_session_maker() as session:
            user = _user("meta1")
            org = _org("meta1")
            session.add(user)
            session.add(org)
            await session.flush()

            project = _project(org.id, "meta1")
            session.add(project)
            await session.flush()

            req1 = _approved_req(project.id, "FR-001")
            arch = _approved_arch(project.id, user.id)
            session.add_all([req1, arch])
            await session.commit()

            result = await svc.generate_project_plan(
                db=session,
                project_id=project.id,
                user_request="Build MVP",
                user_id=user.id,
            )

            gen_id = uuid.UUID(result["generation_id"])
            gen = await session.get(ProjectPlanGeneration, gen_id)
            assert gen.agent_type == "Project Planner Agent"
            assert gen.agent_version == "project-planner-v1"
            assert gen.prompt_version == "1.0"
            assert gen.model_provider == "mock"
            assert gen.model_name == settings.LLM_MODEL
    finally:
        settings.LLM_PROVIDER = original_provider
