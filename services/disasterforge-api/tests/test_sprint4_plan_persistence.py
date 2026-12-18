"""
Sprint 4.3C — Project Plan Persistence & Versioning Test Suite.

Tests the persistence/versioning boundary that transforms a successful
ProjectPlanningResult into the ProjectPlan hierarchy:

  ProjectPlan
   ├── ProjectMilestone
   │     └── ProjectEpic
   │           └── ProjectTask
   │                 ├── child ProjectTask(s)
   │                 └── ProjectTaskDependency

This also covers traceability (requirement / architecture component / API /
data entity mappings) and generation-to-plan linkage, plus versioning,
atomic rollback, and duplicate protection.

No real LLM calls are made — ProjectPlanningResult objects are constructed
directly and generation records are seeded via the repository.
"""
import uuid
import pytest
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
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
)
from app.models.plan import (
    ProjectPlan,
    ProjectMilestone,
    ProjectEpic,
    ProjectTask,
    ProjectTaskDependency,
    ProjectPlanGeneration,
)
from app.repositories.plan import PlanRepository
from app.services.plan import ProjectPlanningService
from ai_engine.agents.agents import (
    ProjectPlanningResult,
    MilestoneProposal,
    EpicProposal,
    TaskProposal,
    TaskDependencyProposal,
    RequirementMappingProposal,
    ArchitectureMappingProposal,
)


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
        description="A test project for persistence",
        disaster_type="flood",
        organization_id=org_id,
    )


def _approved_req(project_id, code):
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


def _arch_component(arch_id, code="CMP-001"):
    return ArchitectureComponent(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        component_code=code,
        name=f"Component {code}",
        component_type="SERVICE",
        description=f"Component {code} description",
        responsibilities=["Routing"],
        technology="Python",
        source="AI_GENERATED",
    )


def _arch_data_entity(arch_id, code="ENT-001"):
    return ArchitectureDataEntity(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        entity_code=code,
        name=f"Entity {code}",
        description=f"Entity {code} description",
        attributes={"id": "UUID"},
        source="AI_GENERATED",
    )


def _arch_api(arch_id, code="API-001"):
    return ArchitectureApi(
        id=uuid.uuid4(),
        architecture_id=arch_id,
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


def _arch_decision(arch_id, code="ADR-001"):
    return ArchitectureDecision(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        decision_code=code,
        title=f"Decision {code}",
        context="Scaling context",
        decision="Use modular monolith",
        rationale="Simplicity",
        alternatives="Microservices",
        consequences="Faster delivery",
        source="AI_GENERATED",
    )


def _build_planning_result(version_suffix="1"):
    """Build a deterministic, valid ProjectPlanningResult mirroring the mock output."""
    return ProjectPlanningResult(
        plan_title=f"FloodShield Implementation Plan v{version_suffix}",
        plan_summary="A structured implementation plan for the FloodShield system.",
        milestones=[
            MilestoneProposal(code="M-001", name="Foundation", description="Infrastructure.", order_index=1),
            MilestoneProposal(code="M-002", name="Core Features", description="Core features.", order_index=2),
        ],
        epics=[
            EpicProposal(code="EPIC-001", name="Infra", description="Infra setup.", priority="CRITICAL", milestone_code="M-001", order_index=1),
            EpicProposal(code="EPIC-002", name="SOS & Dispatch", description="SOS implementation.", priority="HIGH", milestone_code="M-002", order_index=2),
        ],
        tasks=[
            TaskProposal(code="TASK-001", title="DB schema", description="Migrations for incidents.", task_type="DATABASE", priority="CRITICAL", epic_code="EPIC-001", estimated_effort=8.0, effort_unit="HOURS", order_index=1),
            TaskProposal(code="TASK-002", title="Auth service", description="JWT auth.", task_type="BACKEND", priority="CRITICAL", epic_code="EPIC-001", estimated_effort=12.0, effort_unit="HOURS", order_index=2),
            TaskProposal(code="TASK-003", title="SOS endpoint", description="POST /api/v1/incidents/sos.", task_type="API", priority="CRITICAL", epic_code="EPIC-002", estimated_effort=16.0, effort_unit="HOURS", order_index=3),
            TaskProposal(code="TASK-004", title="Dispatch dashboard", description="React dashboard.", task_type="FRONTEND", priority="HIGH", epic_code="EPIC-002", estimated_effort=20.0, effort_unit="HOURS", order_index=4),
            TaskProposal(code="TASK-005", title="SOS integration tests", description="pytest for SOS.", task_type="TESTING", priority="HIGH", epic_code="EPIC-002", parent_task_code="TASK-003", estimated_effort=8.0, effort_unit="HOURS", order_index=5),
        ],
        dependencies=[
            TaskDependencyProposal(predecessor_task_code="TASK-001", successor_task_code="TASK-003", dependency_type="BLOCKS", description="Schema before SOS API."),
        ],
        requirement_mappings=[
            RequirementMappingProposal(requirement_code="FR-001", milestone_codes=["M-002"], epic_codes=["EPIC-002"], task_codes=["TASK-003", "TASK-005"]),
            RequirementMappingProposal(requirement_code="FR-002", milestone_codes=["M-002"], epic_codes=["EPIC-002"], task_codes=["TASK-004"]),
        ],
        architecture_mappings=[
            ArchitectureMappingProposal(task_code="TASK-001", component_codes=["CMP-003"], api_codes=[], data_entity_codes=["ENT-001"]),
            ArchitectureMappingProposal(task_code="TASK-003", component_codes=["CMP-002", "CMP-003"], api_codes=["API-001"], data_entity_codes=["ENT-001"]),
        ],
        assumptions=["A PostgreSQL instance is available."],
        risks=["High concurrent SOS submissions."],
        ambiguities=["Should anonymous SOS submission be supported?"],
    )


async def _seed_context(session, suffix):
    """Seed user, org, project, two approved requirements, and an approved
    architecture with components/entities/APIs/decisions into the given session.
    Returns a dict of context objects."""
    user = _user(suffix)
    org = _org(suffix)
    session.add(user)
    session.add(org)
    await session.flush()

    project = _project(org.id, suffix)
    session.add(project)
    await session.flush()

    req1 = _approved_req(project.id, "FR-001")
    req2 = _approved_req(project.id, "FR-002")
    arch = _approved_arch(project.id, user.id)
    comp1 = _arch_component(arch.id, "CMP-001")
    comp2 = _arch_component(arch.id, "CMP-002")
    comp3 = _arch_component(arch.id, "CMP-003")
    ent = _arch_data_entity(arch.id, "ENT-001")
    api = _arch_api(arch.id, "API-001")
    dec = _arch_decision(arch.id, "ADR-001")
    session.add_all([req1, req2, arch, comp1, comp2, comp3, ent, api, dec])
    await session.commit()

    return {
        "user": user,
        "org": org,
        "project": project,
        "req1": req1,
        "req2": req2,
        "arch": arch,
        "component_codes": ["CMP-001", "CMP-002", "CMP-003"],
    }


async def _create_generation(session, ctx, status="GENERATED"):
    """Create a GENERATED ProjectPlanGeneration record for the ctx project."""
    repo = PlanRepository()
    return await repo.create_generation(
        db=session,
        project_id=ctx["project"].id,
        source_architecture_id=ctx["arch"].id,
        source_architecture_version=ctx["arch"].version,
        agent_type="Project Planner Agent",
        agent_version="project-planner-v1",
        prompt_version="1.0",
        model_provider="mock",
        model_name="mock-model",
        input_payload={"project_name": ctx["project"].name},
        approved_requirement_snapshot=[],
        approved_architecture_snapshot={"version": ctx["arch"].version},
        created_by=ctx["user"].id,
    )


# ---------------------------------------------------------------------------
# Test bundles
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_persist_creates_plan():
    """A successful planning result creates a ProjectPlan for the project."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "p1")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )

        assert plan is not None
        assert plan.project_id == ctx["project"].id
        fetched = await session.get(ProjectPlan, plan.id)
        assert fetched is not None
        assert fetched.title == "FloodShield Implementation Plan v1"
        assert fetched.status == "DRAFT"
        assert fetched.source == "AI_GENERATED"
        assert fetched.source_architecture_id == ctx["arch"].id


@pytest.mark.anyio
async def test_first_plan_version_is_one():
    """First persisted plan for a project gets version 1."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "v1")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )
        assert plan.version == 1


@pytest.mark.anyio
async def test_second_plan_version_is_two():
    """A second generated plan for the same project becomes version 2."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "v2")

        gen1 = await _create_generation(session, ctx)
        await session.commit()
        plan1 = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen1.id,
            planning_result=_build_planning_result("1"),
            created_by=ctx["user"].id,
        )
        assert plan1.version == 1

        gen2 = await _create_generation(session, ctx)
        await session.commit()
        plan2 = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen2.id,
            planning_result=_build_planning_result("2"),
            created_by=ctx["user"].id,
        )
        assert plan2.version == 2

        repo = PlanRepository()
        plans = await repo.list_plans_by_project(session, ctx["project"].id)
        assert len(plans) == 2
        versions = {p.version for p in plans}
        assert versions == {1, 2}


@pytest.mark.anyio
async def test_existing_approved_plan_preserved():
    """An existing APPROVED plan is preserved when a new version is generated."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "appr")

        approved = ProjectPlan(
            id=uuid.uuid4(),
            project_id=ctx["project"].id,
            version=1,
            title="Approved Plan",
            description="Approved plan desc",
            status="APPROVED",
            source="AI_GENERATED",
            source_architecture_id=ctx["arch"].id,
            source_architecture_version=ctx["arch"].version,
            created_by=ctx["user"].id,
        )
        session.add(approved)
        await session.commit()

        gen = await _create_generation(session, ctx)
        await session.commit()
        new_plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result("2"),
            created_by=ctx["user"].id,
        )

        untouched = await session.get(ProjectPlan, approved.id)
        assert untouched.status == "APPROVED"
        assert untouched.title == "Approved Plan"
        assert untouched.version == 1
        assert new_plan.version == 2
        assert new_plan.id != approved.id


@pytest.mark.anyio
async def test_milestones_persisted():
    """Persisted plan has all milestones with codes and order."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "ms")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )

        result = await session.execute(
            select(ProjectMilestone).filter(ProjectMilestone.plan_id == plan.id)
            .order_by(ProjectMilestone.order_index)
        )
        milestones = result.scalars().all()
        assert len(milestones) == 2
        assert [m.milestone_code for m in milestones] == ["M-001", "M-002"]
        assert milestones[0].order_index == 1


@pytest.mark.anyio
async def test_epics_persisted():
    """Persisted plan has all epics linked to milestones."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "ep")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )

        result = await session.execute(
            select(ProjectEpic)
            .filter(ProjectEpic.plan_id == plan.id)
            .options(selectinload(ProjectEpic.milestone))
        )
        epics = result.scalars().all()
        assert len(epics) == 2
        epic_codes = {e.epic_code for e in epics}
        assert epic_codes == {"EPIC-001", "EPIC-002"}

        ms_result = await session.execute(
            select(ProjectMilestone).filter(ProjectMilestone.plan_id == plan.id)
        )
        milestone_ids = {m.id for m in ms_result.scalars().all()}
        for e in epics:
            assert e.milestone_id in milestone_ids
            assert e.milestone.milestone_code.isdigit() or e.milestone.milestone_code.startswith("M-")


@pytest.mark.anyio
async def test_tasks_persisted():
    """Persisted plan has all tasks with codes, effort, and type."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "tk")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )

        result = await session.execute(
            select(ProjectTask).filter(ProjectTask.plan_id == plan.id)
        )
        tasks = result.scalars().all()
        assert len(tasks) == 5
        task_codes = {t.task_code for t in tasks}
        assert task_codes == {"TASK-001", "TASK-002", "TASK-003", "TASK-004", "TASK-005"}
        t3 = next(t for t in tasks if t.task_code == "TASK-003")
        assert t3.task_type == "API"
        assert t3.estimated_effort == 16.0
        assert t3.effort_unit == "HOURS"
        assert t3.status == "TODO"


@pytest.mark.anyio
async def test_parent_task_relationships_persisted():
    """Parent task relationships are resolved via task codes."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "pt")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )

        result = await session.execute(
            select(ProjectTask).filter(ProjectTask.plan_id == plan.id)
        )
        tasks = {t.task_code: t for t in result.scalars().all()}
        assert tasks["TASK-005"].parent_task_id == tasks["TASK-003"].id
        assert tasks["TASK-001"].parent_task_id is None


@pytest.mark.anyio
async def test_task_dependencies_persisted():
    """Task dependencies are persisted using resolved task codes."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "dp")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )

        result = await session.execute(
            select(ProjectTask).filter(ProjectTask.plan_id == plan.id)
        )
        tasks = {t.task_code: t for t in result.scalars().all()}
        dep_result = await session.execute(
            select(ProjectTaskDependency).filter(ProjectTaskDependency.plan_id == plan.id)
        )
        deps = dep_result.scalars().all()
        assert len(deps) == 1
        dep = deps[0]
        assert dep.predecessor_task_id == tasks["TASK-001"].id
        assert dep.successor_task_id == tasks["TASK-003"].id
        assert dep.dependency_type == "BLOCKS"


@pytest.mark.anyio
async def test_requirement_traceability_persisted():
    """Requirement mappings are persisted for tasks, epics, and milestones."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "rtr")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )

        task_result = await session.execute(
            select(ProjectTask)
            .filter(ProjectTask.plan_id == plan.id)
            .options(selectinload(ProjectTask.requirements))
        )
        tasks = {t.task_code: t for t in task_result.scalars().all()}
        t3 = tasks["TASK-003"]
        t4 = tasks["TASK-004"]
        t5 = tasks["TASK-005"]

        assert {r.requirement_code for r in t3.requirements} == {"FR-001"}
        assert {r.requirement_code for r in t5.requirements} == {"FR-001"}
        assert {r.requirement_code for r in t4.requirements} == {"FR-002"}

        epic_result = await session.execute(
            select(ProjectEpic)
            .filter(ProjectEpic.plan_id == plan.id)
            .options(selectinload(ProjectEpic.requirements))
        )
        epic = next(e for e in epic_result.scalars().all() if e.epic_code == "EPIC-002")
        assert {r.requirement_code for r in epic.requirements} == {"FR-001", "FR-002"}

        ms_result = await session.execute(
            select(ProjectMilestone)
            .filter(ProjectMilestone.plan_id == plan.id)
            .options(selectinload(ProjectMilestone.requirements))
        )
        ms = next(m for m in ms_result.scalars().all() if m.milestone_code == "M-002")
        assert {r.requirement_code for r in ms.requirements} == {"FR-001", "FR-002"}


@pytest.mark.anyio
async def test_architecture_component_traceability_persisted():
    """Task -> architecture component mappings are persisted."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "cmp")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )

        task_result = await session.execute(
            select(ProjectTask)
            .filter(ProjectTask.plan_id == plan.id)
            .options(selectinload(ProjectTask.components))
        )
        t3 = next(t for t in task_result.scalars().all() if t.task_code == "TASK-003")
        comp_codes = {c.component_code for c in t3.components}
        assert comp_codes == {"CMP-002", "CMP-003"}


@pytest.mark.anyio
async def test_architecture_api_traceability_persisted():
    """Task -> architecture API mappings are persisted."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "api")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )

        task_result = await session.execute(
            select(ProjectTask)
            .filter(ProjectTask.plan_id == plan.id)
            .options(selectinload(ProjectTask.apis))
        )
        t3 = next(t for t in task_result.scalars().all() if t.task_code == "TASK-003")
        api_codes = {a.api_code for a in t3.apis}
        assert api_codes == {"API-001"}


@pytest.mark.anyio
async def test_architecture_data_entity_traceability_persisted():
    """Task -> architecture data entity mappings are persisted."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "ent")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )

        task_result = await session.execute(
            select(ProjectTask)
            .filter(ProjectTask.plan_id == plan.id)
            .options(
                selectinload(ProjectTask.data_entities),
                selectinload(ProjectTask.components),
            )
        )
        tasks = {t.task_code: t for t in task_result.scalars().all()}
        t1 = tasks["TASK-001"]
        t3 = tasks["TASK-003"]
        assert {e.entity_code for e in t1.data_entities} == {"ENT-001"}
        assert {e.entity_code for e in t3.data_entities} == {"ENT-001"}


@pytest.mark.anyio
async def test_generation_linked_to_plan():
    """The successful generation record is linked to the created plan."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "glnk")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )

        gen_fetched = await session.get(ProjectPlanGeneration, gen.id)
        assert gen_fetched.plan_id == plan.id


@pytest.mark.anyio
async def test_persisted_hierarchy_references_correct_project():
    """All hierarchy records reference the correct project."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "proj")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )

        assert plan.project_id == ctx["project"].id
        assert plan.source_architecture_id == ctx["arch"].id

        milestone_result = await session.execute(
            select(ProjectMilestone)
            .join(ProjectPlan, ProjectMilestone.plan_id == ProjectPlan.id)
            .filter(ProjectPlan.project_id == ctx["project"].id)
        )
        for m in milestone_result.scalars().all():
            assert m.plan.project_id == ctx["project"].id

        epic_result = await session.execute(
            select(ProjectEpic)
            .join(ProjectPlan, ProjectEpic.plan_id == ProjectPlan.id)
            .filter(ProjectPlan.project_id == ctx["project"].id)
        )
        for e in epic_result.scalars().all():
            assert e.plan.project_id == ctx["project"].id


@pytest.mark.anyio
async def test_persistence_failure_rolls_back_hierarchy():
    """A persistence failure rolls back the entire plan hierarchy."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "rb")
        gen = await _create_generation(session, ctx)
        await session.commit()

        # Capture scalar identifiers BEFORE the rollback expires session objects
        project_id = ctx["project"].id
        gen_id = gen.id

        # Build a result whose task references an epic that does not exist
        bad_result = _build_planning_result()
        bad_result.tasks[0] = TaskProposal(
            code="TASK-999",
            title="Broken task",
            description="Broken task desc",
            task_type="OTHER",
            priority="LOW",
            epic_code="EPIC-NOPE",
            estimated_effort=1.0,
            effort_unit="HOURS",
            order_index=99,
        )

        with pytest.raises(ValueError, match="unknown epic"):
            await svc.persist_project_plan(
                db=session,
                project_id=project_id,
                generation_id=gen_id,
                planning_result=bad_result,
                created_by=ctx["user"].id,
            )

        plan_count = (
            await session.execute(
                select(func.count()).select_from(ProjectPlan).filter(
                    ProjectPlan.project_id == project_id
                )
            )
        ).scalar()
        assert plan_count == 0

        milestone_count = (
            await session.execute(
                select(func.count()).select_from(ProjectMilestone).filter(
                    ProjectMilestone.plan_id.in_(
                        select(ProjectPlan.id).filter(
                            ProjectPlan.project_id == project_id
                        )
                    )
                )
            )
        ).scalar()
        assert milestone_count == 0

        # The generation audit record remains available (still exists)
        gen_fetched = await session.get(ProjectPlanGeneration, gen_id)
        assert gen_fetched is not None


@pytest.mark.anyio
async def test_no_duplicate_hierarchy_records_in_single_operation():
    """One persistence operation creates exactly one of each unique record."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "dup")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )

        plan_count = (
            await session.execute(
                select(func.count()).select_from(ProjectPlan).filter(
                    ProjectPlan.project_id == ctx["project"].id
                )
            )
        ).scalar()
        assert plan_count == 1

        milestone_count = (
            await session.execute(
                select(func.count()).select_from(ProjectMilestone).filter(
                    ProjectMilestone.plan_id == plan.id
                )
            )
        ).scalar()
        assert milestone_count == 2

        epic_count = (
            await session.execute(
                select(func.count()).select_from(ProjectEpic).filter(
                    ProjectEpic.plan_id == plan.id
                )
            )
        ).scalar()
        assert epic_count == 2

        task_count = (
            await session.execute(
                select(func.count()).select_from(ProjectTask).filter(
                    ProjectTask.plan_id == plan.id
                )
            )
        ).scalar()
        assert task_count == 5

        dep_count = (
            await session.execute(
                select(func.count()).select_from(ProjectTaskDependency).filter(
                    ProjectTaskDependency.plan_id == plan.id
                )
            )
        ).scalar()
        assert dep_count == 1


@pytest.mark.anyio
async def test_duplicate_persistence_of_same_generation_blocked():
    """Calling persist twice for the same generation is rejected."""
    svc = ProjectPlanningService()
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "dup2")
        gen = await _create_generation(session, ctx)
        await session.commit()

        plan = await svc.persist_project_plan(
            db=session,
            project_id=ctx["project"].id,
            generation_id=gen.id,
            planning_result=_build_planning_result(),
            created_by=ctx["user"].id,
        )
        assert plan is not None

        with pytest.raises(ValueError, match="already been persisted"):
            await svc.persist_project_plan(
                db=session,
                project_id=ctx["project"].id,
                generation_id=gen.id,
                planning_result=_build_planning_result(),
                created_by=ctx["user"].id,
            )
