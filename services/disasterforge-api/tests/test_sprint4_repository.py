"""
Sprint 4.3A — ProjectPlanningRepository Test Suite.

Tests the data-access layer only. No LLM calls, no API endpoints,
no approval/rejection business logic.

Covers:
  1.  Create and retrieve a ProjectPlan by ID (project-scoped).
  2.  List plans by project.
  3.  Retrieve plan by version.
  4.  Retrieve latest plan (max version).
  5.  Milestone retrieval by plan.
  6.  Epic retrieval by plan.
  7.  Epic retrieval by milestone.
  8.  Task retrieval by plan.
  9.  Root task retrieval (parent_task_id IS NULL).
  10. Child task retrieval.
  11. Dependency retrieval by plan.
  12. Dependency retrieval for specific task.
  13. Generation retrieval by project and by plan.
  14. Generation history ordering (newest first).
  15. Requirement/task traceability query.
  16. Architecture component traceability query.
  17. Project-scoped plan query does NOT return another project's plan.
  18. Project-scoped task query does NOT return another project's task.
"""
import uuid
import pytest
from datetime import datetime, timezone, timedelta
from sqlalchemy import select
from app.db.session import async_session_maker
from app.models.user import User
from app.models.organization import Organization
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.architecture import Architecture, ArchitectureComponent, ArchitectureApi, ArchitectureDataEntity
from app.models.plan import (
    ProjectPlan,
    ProjectMilestone,
    ProjectEpic,
    ProjectTask,
    ProjectTaskDependency,
    ProjectPlanGeneration,
    task_requirements,
    task_components,
    task_apis,
    task_data_entities,
)
from app.repositories.plan import PlanRepository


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
        description="desc",
        disaster_type="flood",
        organization_id=org_id,
    )


def _req(project_id):
    return Requirement(
        id=uuid.uuid4(),
        project_id=project_id,
        requirement_code="FR-001",
        title="SOS Submission",
        description="Submit distress",
        requirement_type="FUNCTIONAL",
        priority="CRITICAL",
        source="AI_GENERATED",
        status="APPROVED",
    )


def _arch(project_id, user_id, version=1):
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


def _plan(project_id, arch_id, arch_version, user_id, version=1, status="DRAFT"):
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


def _milestone(plan_id, code="M-001", index=1):
    return ProjectMilestone(
        id=uuid.uuid4(),
        plan_id=plan_id,
        milestone_code=code,
        name=f"Milestone {code}",
        description="Milestone desc",
        order_index=index,
        target_description="Target",
        source="AI_GENERATED",
    )


def _epic(plan_id, milestone_id, code="EPIC-001", index=1):
    return ProjectEpic(
        id=uuid.uuid4(),
        plan_id=plan_id,
        milestone_id=milestone_id,
        epic_code=code,
        name=f"Epic {code}",
        description="Epic desc",
        priority="HIGH",
        order_index=index,
        source="AI_GENERATED",
    )


def _task(plan_id, epic_id, code="TASK-001", index=1, parent_task_id=None):
    return ProjectTask(
        id=uuid.uuid4(),
        plan_id=plan_id,
        epic_id=epic_id,
        parent_task_id=parent_task_id,
        task_code=code,
        title=f"Task {code}",
        description="Task desc",
        task_type="BACKEND",
        priority="HIGH",
        status="TODO",
        estimated_effort=4.0,
        effort_unit="HOURS",
        order_index=index,
        source="AI_GENERATED",
    )


def _dep(plan_id, pred_id, succ_id):
    return ProjectTaskDependency(
        id=uuid.uuid4(),
        plan_id=plan_id,
        predecessor_task_id=pred_id,
        successor_task_id=succ_id,
        dependency_type="BLOCKS",
        description="Predecessor must finish first.",
    )


def _gen(project_id, arch_id, arch_version, user_id, plan_id=None, created_at=None):
    gen = ProjectPlanGeneration(
        id=uuid.uuid4(),
        project_id=project_id,
        plan_id=plan_id,
        source_architecture_id=arch_id,
        source_architecture_version=arch_version,
        agent_type="project-planner",
        agent_version="project-planner-v1",
        prompt_version="1.0",
        input_payload={"test": True},
        approved_requirement_snapshot=[],
        approved_architecture_snapshot={},
        model_provider="mock",
        model_name="mock-model",
        status="GENERATED",
        created_by=user_id,
    )
    if created_at:
        gen.created_at = created_at
    return gen


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_create_and_retrieve_plan_by_id():
    """Test 1: Create and retrieve a ProjectPlan by ID with project boundary check."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("1"); org = _org("1")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "1")
        session.add(project)
        await session.flush()
        arch = _arch(project.id, user.id)
        session.add(arch)
        await session.flush()
        plan = _plan(project.id, arch.id, arch.version, user.id)
        session.add(plan)
        await session.flush()
        await session.commit()

        result = await repo.get_plan_by_id(session, project.id, plan.id)
        assert result is not None
        assert result.id == plan.id
        assert result.title == plan.title

        # Verify project boundary: using a different project_id returns None
        other_project_id = uuid.uuid4()
        result_miss = await repo.get_plan_by_id(session, other_project_id, plan.id)
        assert result_miss is None


@pytest.mark.anyio
async def test_list_plans_by_project():
    """Test 2: List plans by project, optionally filtered by status."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("2"); org = _org("2")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "2")
        session.add(project)
        await session.flush()
        arch = _arch(project.id, user.id)
        session.add(arch)
        await session.flush()
        plan_a = _plan(project.id, arch.id, arch.version, user.id, version=1, status="DRAFT")
        plan_b = _plan(project.id, arch.id, arch.version, user.id, version=2, status="APPROVED")
        session.add(plan_a); session.add(plan_b)
        await session.commit()

        all_plans = await repo.list_plans_by_project(session, project.id)
        assert len(all_plans) == 2

        approved = await repo.list_plans_by_project(session, project.id, status_filter="APPROVED")
        assert len(approved) == 1
        assert approved[0].status == "APPROVED"


@pytest.mark.anyio
async def test_retrieve_plan_by_version():
    """Test 3: Retrieve plan by specific version within a project."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("3"); org = _org("3")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "3")
        session.add(project)
        await session.flush()
        arch = _arch(project.id, user.id)
        session.add(arch)
        await session.flush()
        plan = _plan(project.id, arch.id, arch.version, user.id, version=3)
        session.add(plan)
        await session.commit()

        result = await repo.get_plan_by_version(session, project.id, 3)
        assert result is not None
        assert result.version == 3

        # Wrong version returns None
        result_miss = await repo.get_plan_by_version(session, project.id, 99)
        assert result_miss is None


@pytest.mark.anyio
async def test_retrieve_latest_plan():
    """Test 4: get_latest_plan returns the plan with the highest version number."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("4"); org = _org("4")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "4")
        session.add(project)
        await session.flush()
        arch = _arch(project.id, user.id)
        session.add(arch)
        await session.flush()
        plan1 = _plan(project.id, arch.id, arch.version, user.id, version=1)
        plan2 = _plan(project.id, arch.id, arch.version, user.id, version=2)
        session.add(plan1); session.add(plan2)
        await session.commit()

        latest = await repo.get_latest_plan(session, project.id)
        assert latest is not None
        assert latest.version == 2


@pytest.mark.anyio
async def test_milestone_retrieval():
    """Test 5: List milestones by plan ordered by order_index."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("5"); org = _org("5")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "5")
        session.add(project)
        await session.flush()
        arch = _arch(project.id, user.id)
        session.add(arch)
        await session.flush()
        plan = _plan(project.id, arch.id, arch.version, user.id)
        session.add(plan)
        await session.flush()
        m1 = _milestone(plan.id, "M-001", 1)
        m2 = _milestone(plan.id, "M-002", 2)
        session.add(m1); session.add(m2)
        await session.commit()

        milestones = await repo.list_milestones_by_plan(session, plan.id)
        assert len(milestones) == 2
        assert milestones[0].milestone_code == "M-001"
        assert milestones[1].milestone_code == "M-002"

        # get_milestone_by_id scoped to plan
        fetched = await repo.get_milestone_by_id(session, m1.id, plan_id=plan.id)
        assert fetched is not None
        assert fetched.id == m1.id


@pytest.mark.anyio
async def test_epic_retrieval():
    """Test 6: List epics by plan and by milestone ordered by order_index."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("6"); org = _org("6")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "6")
        session.add(project)
        await session.flush()
        arch = _arch(project.id, user.id)
        session.add(arch)
        await session.flush()
        plan = _plan(project.id, arch.id, arch.version, user.id)
        session.add(plan)
        await session.flush()
        m1 = _milestone(plan.id, "M-001", 1)
        session.add(m1)
        await session.flush()
        e1 = _epic(plan.id, m1.id, "EPIC-001", 1)
        e2 = _epic(plan.id, m1.id, "EPIC-002", 2)
        session.add(e1); session.add(e2)
        await session.commit()

        all_epics = await repo.list_epics_by_plan(session, plan.id)
        assert len(all_epics) == 2
        assert all_epics[0].epic_code == "EPIC-001"

        milestone_epics = await repo.list_epics_by_milestone(session, m1.id)
        assert len(milestone_epics) == 2


@pytest.mark.anyio
async def test_task_retrieval():
    """Test 7: List tasks by plan ordered by order_index."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("7"); org = _org("7")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "7")
        session.add(project)
        await session.flush()
        arch = _arch(project.id, user.id)
        session.add(arch)
        await session.flush()
        plan = _plan(project.id, arch.id, arch.version, user.id)
        session.add(plan)
        await session.flush()
        m = _milestone(plan.id)
        session.add(m)
        await session.flush()
        e = _epic(plan.id, m.id)
        session.add(e)
        await session.flush()
        t1 = _task(plan.id, e.id, "TASK-001", 1)
        t2 = _task(plan.id, e.id, "TASK-002", 2)
        session.add(t1); session.add(t2)
        await session.commit()

        tasks = await repo.list_tasks_by_plan(session, plan.id)
        assert len(tasks) == 2
        assert tasks[0].task_code == "TASK-001"

        task = await repo.get_task_by_id(session, t1.id, plan_id=plan.id)
        assert task is not None
        assert task.id == t1.id


@pytest.mark.anyio
async def test_root_task_retrieval():
    """Test 8: list_root_tasks returns only tasks where parent_task_id IS NULL."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("8"); org = _org("8")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "8")
        session.add(project)
        await session.flush()
        arch = _arch(project.id, user.id)
        session.add(arch)
        await session.flush()
        plan = _plan(project.id, arch.id, arch.version, user.id)
        session.add(plan)
        await session.flush()
        m = _milestone(plan.id)
        session.add(m)
        await session.flush()
        e = _epic(plan.id, m.id)
        session.add(e)
        await session.flush()
        root = _task(plan.id, e.id, "TASK-001", 1)
        session.add(root)
        await session.flush()
        child = _task(plan.id, e.id, "TASK-002", 2, parent_task_id=root.id)
        session.add(child)
        await session.commit()

        roots = await repo.list_root_tasks(session, plan.id)
        assert len(roots) == 1
        assert roots[0].task_code == "TASK-001"


@pytest.mark.anyio
async def test_child_task_retrieval():
    """Test 9: list_child_tasks returns direct subtasks of a parent."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("9"); org = _org("9")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "9")
        session.add(project)
        await session.flush()
        arch = _arch(project.id, user.id)
        session.add(arch)
        await session.flush()
        plan = _plan(project.id, arch.id, arch.version, user.id)
        session.add(plan)
        await session.flush()
        m = _milestone(plan.id)
        session.add(m)
        await session.flush()
        e = _epic(plan.id, m.id)
        session.add(e)
        await session.flush()
        root = _task(plan.id, e.id, "TASK-001", 1)
        session.add(root)
        await session.flush()
        child1 = _task(plan.id, e.id, "TASK-002", 2, parent_task_id=root.id)
        child2 = _task(plan.id, e.id, "TASK-003", 3, parent_task_id=root.id)
        session.add(child1); session.add(child2)
        await session.commit()

        children = await repo.list_child_tasks(session, root.id)
        assert len(children) == 2
        codes = {c.task_code for c in children}
        assert "TASK-002" in codes
        assert "TASK-003" in codes


@pytest.mark.anyio
async def test_dependency_retrieval():
    """Test 10: list_dependencies_by_plan and list_dependencies_for_task."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("10"); org = _org("10")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "10")
        session.add(project)
        await session.flush()
        arch = _arch(project.id, user.id)
        session.add(arch)
        await session.flush()
        plan = _plan(project.id, arch.id, arch.version, user.id)
        session.add(plan)
        await session.flush()
        m = _milestone(plan.id)
        session.add(m)
        await session.flush()
        e = _epic(plan.id, m.id)
        session.add(e)
        await session.flush()
        t1 = _task(plan.id, e.id, "TASK-001", 1)
        t2 = _task(plan.id, e.id, "TASK-002", 2)
        session.add(t1); session.add(t2)
        await session.flush()
        dep = _dep(plan.id, t1.id, t2.id)
        session.add(dep)
        await session.commit()

        all_deps = await repo.list_dependencies_by_plan(session, plan.id)
        assert len(all_deps) == 1
        assert all_deps[0].dependency_type == "BLOCKS"

        # Both t1 and t2 should have the dependency returned
        t1_deps = await repo.list_dependencies_for_task(session, t1.id)
        assert len(t1_deps) == 1

        t2_deps = await repo.list_dependencies_for_task(session, t2.id)
        assert len(t2_deps) == 1

        dep_by_id = await repo.get_dependency_by_id(session, dep.id, plan_id=plan.id)
        assert dep_by_id is not None


@pytest.mark.anyio
async def test_generation_retrieval():
    """Test 11: get_generation_by_id and list_generations_by_plan."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("11"); org = _org("11")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "11")
        session.add(project)
        await session.flush()
        arch = _arch(project.id, user.id)
        session.add(arch)
        await session.flush()
        plan = _plan(project.id, arch.id, arch.version, user.id)
        session.add(plan)
        await session.flush()
        gen = _gen(project.id, arch.id, arch.version, user.id, plan_id=plan.id)
        session.add(gen)
        await session.commit()

        fetched = await repo.get_generation_by_id(session, project.id, gen.id)
        assert fetched is not None
        assert fetched.id == gen.id

        plan_gens = await repo.list_generations_by_plan(session, plan.id)
        assert len(plan_gens) == 1


@pytest.mark.anyio
async def test_generation_history_ordering():
    """Test 12: list_generations_by_project returns newest generation first."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("12"); org = _org("12")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "12")
        session.add(project)
        await session.flush()
        arch = _arch(project.id, user.id)
        session.add(arch)
        await session.flush()

        now = datetime.now(timezone.utc)
        gen_old = _gen(project.id, arch.id, arch.version, user.id, created_at=now - timedelta(hours=2))
        gen_new = _gen(project.id, arch.id, arch.version, user.id, created_at=now)
        session.add(gen_old)
        await session.flush()
        session.add(gen_new)
        await session.commit()

        gens = await repo.list_generations_by_project(session, project.id)
        assert len(gens) == 2
        # Newest first
        assert gens[0].id == gen_new.id


@pytest.mark.anyio
async def test_requirement_task_traceability():
    """Test 13: list_requirements_for_task and list_tasks_for_requirement."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("13"); org = _org("13")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "13")
        session.add(project)
        await session.flush()
        req = _req(project.id)
        arch = _arch(project.id, user.id)
        session.add(req); session.add(arch)
        await session.flush()
        plan = _plan(project.id, arch.id, arch.version, user.id)
        session.add(plan)
        await session.flush()
        m = _milestone(plan.id)
        session.add(m)
        await session.flush()
        e = _epic(plan.id, m.id)
        session.add(e)
        await session.flush()
        task = _task(plan.id, e.id)
        task.requirements = [req]
        session.add(task)
        await session.commit()

        reqs = await repo.list_requirements_for_task(session, task.id)
        assert len(reqs) == 1
        assert reqs[0].id == req.id

        tasks = await repo.list_tasks_for_requirement(session, req.id, plan_id=plan.id)
        assert len(tasks) == 1
        assert tasks[0].id == task.id


@pytest.mark.anyio
async def test_architecture_task_traceability():
    """Test 14: Architecture component/API/entity traceability queries for tasks."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("14"); org = _org("14")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "14")
        session.add(project)
        await session.flush()
        arch = _arch(project.id, user.id)
        session.add(arch)
        await session.flush()

        component = ArchitectureComponent(
            id=uuid.uuid4(),
            architecture_id=arch.id,
            component_code="CMP-001",
            name="API Gateway",
            component_type="BACKEND",
            description="Routes requests",
            responsibilities=["Routing"],
            technology="FastAPI",
            source="AI_GENERATED",
        )
        api = ArchitectureApi(
            id=uuid.uuid4(),
            architecture_id=arch.id,
            api_code="API-001",
            name="Submit SOS",
            method="POST",
            path="/api/v1/sos",
            description="SOS route",
            request_schema={},
            response_schema={},
            authentication_required=True,
            source="AI_GENERATED",
        )
        entity = ArchitectureDataEntity(
            id=uuid.uuid4(),
            architecture_id=arch.id,
            entity_code="ENT-001",
            name="Incident",
            description="Emergency incident",
            attributes={},
            source="AI_GENERATED",
        )
        session.add(component); session.add(api); session.add(entity)
        await session.flush()

        plan = _plan(project.id, arch.id, arch.version, user.id)
        session.add(plan)
        await session.flush()
        m = _milestone(plan.id)
        session.add(m)
        await session.flush()
        e = _epic(plan.id, m.id)
        session.add(e)
        await session.flush()
        task = _task(plan.id, e.id)
        task.components = [component]
        task.apis = [api]
        task.data_entities = [entity]
        session.add(task)
        await session.commit()

        comps = await repo.list_components_for_task(session, task.id)
        assert len(comps) == 1
        assert comps[0].component_code == "CMP-001"

        apis = await repo.list_apis_for_task(session, task.id)
        assert len(apis) == 1
        assert apis[0].api_code == "API-001"

        entities = await repo.list_data_entities_for_task(session, task.id)
        assert len(entities) == 1
        assert entities[0].entity_code == "ENT-001"


@pytest.mark.anyio
async def test_project_scoped_plan_isolation():
    """Test 15: get_plan_by_id does NOT return another project's plan."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("15"); org = _org("15")
        session.add(user); session.add(org)
        await session.flush()
        project_a = _project(org.id, "15A")
        project_b = _project(org.id, "15B")
        session.add(project_a); session.add(project_b)
        await session.flush()
        arch_a = _arch(project_a.id, user.id)
        session.add(arch_a)
        await session.flush()
        plan_a = _plan(project_a.id, arch_a.id, arch_a.version, user.id)
        session.add(plan_a)
        await session.commit()

        # project_b must not see project_a's plan
        result = await repo.get_plan_by_id(session, project_b.id, plan_a.id)
        assert result is None


@pytest.mark.anyio
async def test_project_scoped_task_isolation():
    """Test 16: get_task_by_id scoped to plan_id does NOT return another plan's task."""
    repo = PlanRepository()
    async with async_session_maker() as session:
        user = _user("16"); org = _org("16")
        session.add(user); session.add(org)
        await session.flush()
        project = _project(org.id, "16")
        session.add(project)
        await session.flush()
        arch = _arch(project.id, user.id)
        session.add(arch)
        await session.flush()
        plan_a = _plan(project.id, arch.id, arch.version, user.id, version=1)
        plan_b = _plan(project.id, arch.id, arch.version, user.id, version=2)
        session.add(plan_a); session.add(plan_b)
        await session.flush()
        m = _milestone(plan_a.id)
        session.add(m)
        await session.flush()
        e = _epic(plan_a.id, m.id)
        session.add(e)
        await session.flush()
        task_in_a = _task(plan_a.id, e.id)
        session.add(task_in_a)
        await session.commit()

        # Querying task_in_a with plan_b's ID must return None
        result = await repo.get_task_by_id(session, task_in_a.id, plan_id=plan_b.id)
        assert result is None
