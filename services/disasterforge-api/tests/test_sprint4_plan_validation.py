"""
Sprint 4.3D — Plan Business Validation & Graph Integrity Test Suite.

Validates the PlanValidator read-only business layer:
  - Source artifact approval (requirements + architecture)
  - Project isolation / ownership
  - Parent-task graph integrity (self/circular/multi cycles)
  - Dependency graph integrity (DAG)
  - Cross-plan integrity
  - Traceability integrity
  - Plan immutability / status semantics
  - Read-only behavior (validation never mutates data)

No LLM calls and no API endpoints are exercised.
"""
import uuid
import pytest
from sqlalchemy import select, func
from app.db.session import async_session_maker
from app.models.user import User
from app.models.organization import Organization
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.architecture import (
    Architecture,
    ArchitectureComponent,
    ArchitectureApi,
    ArchitectureDataEntity,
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
from app.services.plan_validator import (
    PlanValidator,
    PlanValidationError,
    plan_validator,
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
        description="A test project",
        disaster_type="flood",
        organization_id=org_id,
    )


def _req(project_id, code, status="APPROVED"):
    return Requirement(
        id=uuid.uuid4(),
        project_id=project_id,
        requirement_code=code,
        title=f"Requirement {code}",
        description=f"Description for {code}",
        requirement_type="FUNCTIONAL",
        priority="HIGH",
        source="AI_GENERATED",
        status=status,
    )


def _arch(project_id, user_id, version=1, status="APPROVED"):
    return Architecture(
        id=uuid.uuid4(),
        project_id=project_id,
        version=version,
        title="Architecture",
        architecture_style="MODULAR_MONOLITH",
        description="Modular monolith",
        status=status,
        source="AI_GENERATED",
        created_by=user_id,
    )


def _component(arch_id, code="CMP-001"):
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


def _entity(arch_id, code="ENT-001"):
    return ArchitectureDataEntity(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        entity_code=code,
        name=f"Entity {code}",
        description=f"Entity {code} description",
        attributes={"id": "UUID"},
        source="AI_GENERATED",
    )


def _api(arch_id, code="API-001"):
    return ArchitectureApi(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        api_code=code,
        name=f"API {code}",
        method="POST",
        path="/api/v1/test",
        description=f"API {code} description",
        authentication_required=True,
        source="AI_GENERATED",
    )


def _decision(arch_id, code="ADR-001"):
    return ArchitectureDecision(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        decision_code=code,
        title=f"Decision {code}",
        context="Context",
        decision="Decision",
        rationale="Rationale",
        alternatives="Alternatives",
        consequences="Consequences",
        source="AI_GENERATED",
    )


def _plan(project_id, arch_id, arch_version, user_id, version=1, status="DRAFT"):
    return ProjectPlan(
        id=uuid.uuid4(),
        project_id=project_id,
        version=version,
        title=f"Plan v{version}",
        description="Plan description",
        status=status,
        source="AI_GENERATED",
        source_architecture_id=arch_id,
        source_architecture_version=arch_version,
        created_by=user_id,
    )


def _task(plan_id, code, parent_task_id=None, order_index=1):
    return ProjectTask(
        id=uuid.uuid4(),
        plan_id=plan_id,
        epic_id=None,
        parent_task_id=parent_task_id,
        task_code=code,
        title=f"Task {code}",
        description=f"Task {code} description",
        task_type="BACKEND",
        priority="HIGH",
        status="TODO",
        estimated_effort=8.0,
        effort_unit="HOURS",
        order_index=order_index,
        source="AI_GENERATED",
    )


def _dep(plan_id, pred_id, succ_id, dep_type="BLOCKS"):
    return ProjectTaskDependency(
        id=uuid.uuid4(),
        plan_id=plan_id,
        predecessor_task_id=pred_id,
        successor_task_id=succ_id,
        dependency_type=dep_type,
        description="Dependency description",
    )


def _milestone(plan_id, code="M-001"):
    return ProjectMilestone(
        id=uuid.uuid4(),
        plan_id=plan_id,
        milestone_code=code,
        name=f"Milestone {code}",
        description="Milestone description",
        order_index=1,
        target_description="Target",
        source="AI_GENERATED",
    )


def _epic(plan_id, code="EPIC-001", milestone_id=None):
    return ProjectEpic(
        id=uuid.uuid4(),
        plan_id=plan_id,
        milestone_id=milestone_id,
        epic_code=code,
        name=f"Epic {code}",
        description="Epic description",
        priority="HIGH",
        order_index=1,
        source="AI_GENERATED",
    )


async def _seed_context(session, suffix):
    """Seed a user, org, project, an approved req, and an approved architecture."""
    user = _user(suffix)
    org = _org(suffix)
    project = _project(org.id, suffix)
    req = _req(project.id, "FR-001")
    arch = _arch(project.id, user.id)
    comp = _component(arch.id, "CMP-001")
    ent = _entity(arch.id, "ENT-001")
    api = _api(arch.id, "API-001")
    dec = _decision(arch.id, "ADR-001")
    session.add_all([user, org, project, req, arch, comp, ent, api, dec])
    await session.commit()
    return {
        "user": user,
        "org": org,
        "project": project,
        "req": req,
        "arch": arch,
        "comp": comp,
        "ent": ent,
        "api": api,
    }


async def _validate(session, plan):
    """Run the full validator and return any PlanValidationError message or None."""
    try:
        await plan_validator.validate_plan(session, plan)
        return None
    except PlanValidationError as exc:
        return str(exc)


# ---------------------------------------------------------------------------
# Source validation
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_unapproved_requirement_rejected():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "u8971")
        # Change the requirement to DRAFT
        ctx["req"].status = "DRAFT"
        await session.commit()

        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        task = _task(plan.id, "TASK-001")
        # Map the DRAFT requirement onto the task so it is validated
        task.requirements = [ctx["req"]]
        session.add_all([plan, task])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "not approved" in msg or "DRAFT" in msg


@pytest.mark.anyio
async def test_rejected_requirement_rejected():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "rejreq")
        ctx["req"].status = "REJECTED"
        await session.commit()

        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        task = _task(plan.id, "TASK-001")
        task.requirements = [ctx["req"]]
        session.add_all([plan, task])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "not approved" in msg or "REJECTED" in msg


@pytest.mark.anyio
async def test_unapproved_architecture_rejected():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "uarch")
        ctx["arch"].status = "DRAFT"
        await session.commit()

        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        session.add(plan)
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "approved" in msg or "DRAFT" in msg


@pytest.mark.anyio
async def test_rejected_architecture_rejected():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "rarch")
        ctx["arch"].status = "REJECTED"
        await session.commit()

        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        session.add(plan)
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "approved" in msg or "REJECTED" in msg


# ---------------------------------------------------------------------------
# Project isolation
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_cross_project_requirement_mapping_rejected():
    async with async_session_maker() as session:
        # Two projects each with their own approved requirement
        ctx1 = await _seed_context(session, "cp1")
        ctx2 = await _seed_context(session, "cp2")

        plan = _plan(ctx1["project"].id, ctx1["arch"].id, ctx1["arch"].version, ctx1["user"].id)
        task = _task(plan.id, "TASK-001")
        # Map a requirement from the OTHER project onto the task
        task.requirements = [ctx2["req"]]
        session.add_all([plan, task])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "another project" in msg or "belongs" in msg


@pytest.mark.anyio
async def test_cross_project_architecture_mapping_rejected():
    async with async_session_maker() as session:
        ctx1 = await _seed_context(session, "xarch1")
        ctx2 = await _seed_context(session, "xarch2")

        plan = _plan(ctx1["project"].id, ctx1["arch"].id, ctx1["arch"].version, ctx1["user"].id)
        task = _task(plan.id, "TASK-001")
        # Attach a component from the OTHER project's architecture
        task.components = [ctx2["comp"]]
        session.add_all([plan, task])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "another project" in msg or "approved architecture" in msg


# ---------------------------------------------------------------------------
# Parent graph
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_self_parent_rejected():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "selfpar")
        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        t1 = _task(plan.id, "TASK-001")
        t1.parent_task_id = t1.id
        session.add_all([plan, t1])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "its own parent" in msg


@pytest.mark.anyio
async def test_two_task_parent_cycle_rejected():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "pcyc2")
        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        t1 = _task(plan.id, "TASK-001")
        t2 = _task(plan.id, "TASK-002")
        t1.parent_task_id = t2.id
        t2.parent_task_id = t1.id
        session.add_all([plan, t1, t2])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "cycle detected" in msg
        assert "TASK-001" in msg and "TASK-002" in msg


@pytest.mark.anyio
async def test_multi_task_parent_cycle_rejected():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "pcyc3")
        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        t1 = _task(plan.id, "TASK-001")
        t2 = _task(plan.id, "TASK-002")
        t3 = _task(plan.id, "TASK-003")
        t1.parent_task_id = t2.id
        t2.parent_task_id = t3.id
        t3.parent_task_id = t1.id
        session.add_all([plan, t1, t2, t3])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "cycle detected" in msg
        assert "TASK-001" in msg and "TASK-002" in msg and "TASK-003" in msg


@pytest.mark.anyio
async def test_valid_parent_hierarchy_accepted():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "valpar")
        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        t1 = _task(plan.id, "TASK-001")
        t2 = _task(plan.id, "TASK-002", parent_task_id=t1.id)
        t3 = _task(plan.id, "TASK-003", parent_task_id=t2.id)
        session.add_all([plan, t1, t2, t3])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is None


# ---------------------------------------------------------------------------
# Dependency graph
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_self_dependency_rejected():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "selfdep")
        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        t1 = _task(plan.id, "TASK-001")
        dep = _dep(plan.id, t1.id, t1.id)
        session.add_all([plan, t1, dep])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "self-dependency" in msg


@pytest.mark.anyio
async def test_two_task_dependency_cycle_rejected():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "dcyc2")
        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        t1 = _task(plan.id, "TASK-001")
        t2 = _task(plan.id, "TASK-002")
        d1 = _dep(plan.id, t1.id, t2.id)
        d2 = _dep(plan.id, t2.id, t1.id)
        session.add_all([plan, t1, t2, d1, d2])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "dependency cycle" in msg or "cycle detected" in msg
        assert "TASK-001" in msg and "TASK-002" in msg


@pytest.mark.anyio
async def test_multi_task_dependency_cycle_rejected():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "dcyc3")
        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        t1 = _task(plan.id, "TASK-001")
        t2 = _task(plan.id, "TASK-002")
        t3 = _task(plan.id, "TASK-003")
        d1 = _dep(plan.id, t1.id, t2.id)
        d2 = _dep(plan.id, t2.id, t3.id)
        d3 = _dep(plan.id, t3.id, t1.id)
        session.add_all([plan, t1, t2, t3, d1, d2, d3])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "dependency cycle" in msg or "cycle detected" in msg
        assert "TASK-001" in msg


@pytest.mark.anyio
async def test_valid_dag_accepted():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "valdag")
        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        t1 = _task(plan.id, "TASK-001")
        t2 = _task(plan.id, "TASK-002")
        t3 = _task(plan.id, "TASK-003")
        d1 = _dep(plan.id, t1.id, t2.id)
        d2 = _dep(plan.id, t1.id, t3.id)
        d3 = _dep(plan.id, t2.id, t3.id)
        session.add_all([plan, t1, t2, t3, d1, d2, d3])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is None


# ---------------------------------------------------------------------------
# Cross-plan integrity
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_cross_plan_dependency_rejected():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "xpdep")
        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        other_plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id, version=2)
        t1 = _task(plan.id, "TASK-001")
        # A second task in a DIFFERENT plan
        t_other = _task(other_plan.id, "TASK-002")
        dep = _dep(plan.id, t1.id, t_other.id)
        session.add_all([plan, other_plan, t1, t_other, dep])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "crosses ProjectPlan" in msg or "not in this plan" in msg


@pytest.mark.anyio
async def test_cross_plan_parent_relationship_rejected():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "xppar")
        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        other_plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id, version=2)
        t1 = _task(plan.id, "TASK-001")
        t_other = _task(other_plan.id, "TASK-002")
        # Make TASK-001's parent a task in another plan
        t1.parent_task_id = t_other.id
        session.add_all([plan, other_plan, t1, t_other])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "crosses ProjectPlan" in msg or "does not exist in this plan" in msg


# ---------------------------------------------------------------------------
# Traceability
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_requirement_mapping_to_wrong_project_rejected():
    async with async_session_maker() as session:
        ctx1 = await _seed_context(session, "trproj1")
        ctx2 = await _seed_context(session, "trproj2")
        plan = _plan(ctx1["project"].id, ctx1["arch"].id, ctx1["arch"].version, ctx1["user"].id)
        task = _task(plan.id, "TASK-001")
        task.requirements = [ctx2["req"]]
        session.add_all([plan, task])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "another project" in msg


@pytest.mark.anyio
async def test_requirement_mapping_to_non_approved_rejected():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "trnonapp")
        # Create a DRAFT requirement in the SAME project
        draft_req = _req(ctx["project"].id, "FR-002", status="DRAFT")
        session.add(draft_req)
        await session.commit()

        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        task = _task(plan.id, "TASK-001")
        task.requirements = [draft_req]
        session.add_all([plan, task])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "not approved" in msg


@pytest.mark.anyio
async def test_architecture_mapping_to_wrong_architecture_rejected():
    async with async_session_maker() as session:
        ctx1 = await _seed_context(session, "aawrong1")
        # Second approved architecture in the same project
        arch2 = _arch(ctx1["project"].id, ctx1["user"].id, version=2)
        comp2 = _component(arch2.id, "CMP-999")
        session.add_all([arch2, comp2])
        await session.commit()

        plan = _plan(ctx1["project"].id, ctx1["arch"].id, ctx1["arch"].version, ctx1["user"].id)
        task = _task(plan.id, "TASK-001")
        # Attach a component from a DIFFERENT (but same-project) architecture
        task.components = [comp2]
        session.add_all([plan, task])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "approved architecture" in msg


@pytest.mark.anyio
async def test_architecture_artifact_from_wrong_project_rejected():
    async with async_session_maker() as session:
        ctx1 = await _seed_context(session, "aawp1")
        ctx2 = await _seed_context(session, "aawp2")
        plan = _plan(ctx1["project"].id, ctx1["arch"].id, ctx1["arch"].version, ctx1["user"].id)
        task = _task(plan.id, "TASK-001")
        task.components = [ctx2["comp"]]
        session.add_all([plan, task])
        await session.flush()

        msg = await _validate(session, plan)
        assert msg is not None
        assert "another project" in msg or "approved architecture" in msg


# ---------------------------------------------------------------------------
# Immutability / status
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_approved_plan_mutation_rejected():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "appr")
        plan = _plan(
            ctx["project"].id, ctx["arch"].id, ctx["arch"].version,
            ctx["user"].id, status="APPROVED",
        )
        session.add(plan)
        await session.flush()

        # assert_plan_mutable must reject APPROVED plans
        with pytest.raises(PlanValidationError, match="APPROVED"):
            plan_validator.assert_plan_mutable(plan)

        # can_mutate_plan returns False
        assert plan_validator.can_mutate_plan(plan) is False


@pytest.mark.anyio
async def test_valid_non_approved_operation_remains_allowed():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "draftop")
        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        session.add(plan)
        await session.flush()

        # DRAFT plans are mutable
        assert plan_validator.can_mutate_plan(plan) is True
        plan_validator.assert_plan_mutable(plan)

        # And the whole plan validates cleanly
        msg = await _validate(session, plan)
        assert msg is None


# ---------------------------------------------------------------------------
# Read-only behavior
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_validation_does_not_mutate_persisted_artifacts():
    async with async_session_maker() as session:
        ctx = await _seed_context(session, "readonly")
        plan = _plan(ctx["project"].id, ctx["arch"].id, ctx["arch"].version, ctx["user"].id)
        t1 = _task(plan.id, "TASK-001")
        t2 = _task(plan.id, "TASK-002", parent_task_id=t1.id)
        dep = _dep(plan.id, t1.id, t2.id)
        task = _task(plan.id, "TASK-003")
        task.requirements = [ctx["req"]]
        task.components = [ctx["comp"]]
        session.add_all([plan, t1, t2, dep, task])
        await session.commit()

        # Capture state BEFORE validation
        plan_id = plan.id
        req_status = ctx["req"].status
        arch_status = ctx["arch"].status
        task_count = (
            await session.execute(
                select(func.count()).select_from(ProjectTask).filter(
                    ProjectTask.plan_id == plan_id
                )
            )
        ).scalar()
        dep_count = (
            await session.execute(
                select(func.count()).select_from(ProjectTaskDependency).filter(
                    ProjectTaskDependency.plan_id == plan_id
                )
            )
        ).scalar()
        plan_count = (
            await session.execute(
                select(func.count()).select_from(ProjectPlan).filter(
                    ProjectPlan.id == plan_id
                )
            )
        ).scalar()

        # Reload the plan and run validation
        reloaded = await session.get(ProjectPlan, plan_id)
        msg = await _validate(session, reloaded)
        assert msg is None

        # Assert nothing changed
        await session.commit()
        assert plan_count == 1
        assert task_count == 3
        assert dep_count == 1
        new_task_count = (
            await session.execute(
                select(func.count()).select_from(ProjectTask).filter(
                    ProjectTask.plan_id == plan_id
                )
            )
        ).scalar()
        new_dep_count = (
            await session.execute(
                select(func.count()).select_from(ProjectTaskDependency).filter(
                    ProjectTaskDependency.plan_id == plan_id
                )
            )
        ).scalar()
        assert new_task_count == task_count
        assert new_dep_count == dep_count

        still_req = await session.get(Requirement, ctx["req"].id)
        still_arch = await session.get(Architecture, ctx["arch"].id)
        assert still_req.status == req_status
        assert still_arch.status == arch_status
