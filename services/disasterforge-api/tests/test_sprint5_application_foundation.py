"""
Sprint 5.1 — Application Generation Domain Foundation Test Suite.

Tests the domain foundation only. No AI, no templates, no filesystem access,
no REST endpoints.

Covers:
  1.  Application creation with project ownership and source plan provenance.
  2.  Source ProjectPlan lifecycle requirement (must be APPROVED).
  3.  Cross-project plan reference rejected (service + database constraint).
  4.  Application status defaults and allowed statuses.
  5.  Module creation, application ownership, unique code within an application.
  6.  Module lookup cannot cross application boundaries.
  7.  Artifact creation, optional module relationship, unique artifact path.
  8.  Artifact lookup cannot cross application boundaries.
  9.  Task -> module / artifact traceability.
  10. Task traceability cannot cross projects.
  11. Project-scoped lookups preserve ownership boundaries.
"""
import uuid
import pytest
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from app.db.session import async_session_maker
from app.models.user import User
from app.models.organization import Organization
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.architecture import Architecture
from app.models.plan import (
    ProjectPlan,
    ProjectMilestone,
    ProjectEpic,
    ProjectTask,
)
from app.models.application import Application, ApplicationModule, ApplicationArtifact
from app.repositories.application import ApplicationRepository
from app.services.application import (
    application_service,
    SourcePlanNotFoundError,
    SourcePlanNotApprovedError,
    ModuleNotInApplicationError,
    TaskNotInProjectError,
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
        description="desc",
        disaster_type="flood",
        organization_id=org_id,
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


def _plan(project_id, arch_id, arch_version, user_id, version=1, status="APPROVED"):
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


def _task(plan_id, epic_id, code="TASK-001", index=1):
    return ProjectTask(
        id=uuid.uuid4(),
        plan_id=plan_id,
        epic_id=epic_id,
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


async def _seed_approved_context(session, suffix="", status="APPROVED"):
    """Seed user/org/project/arch/plan and return the key objects."""
    user = _user(suffix)
    org = _org(suffix)
    session.add(user)
    session.add(org)
    await session.flush()
    project = _project(org.id, suffix)
    session.add(project)
    await session.flush()
    arch = _arch(project.id, user.id)
    session.add(arch)
    await session.flush()
    plan = _plan(project.id, arch.id, arch.version, user.id, status=status)
    session.add(plan)
    await session.flush()
    await session.commit()
    return user, org, project, arch, plan


async def _seed_task(session, project, user, plan, code="TASK-001"):
    """Seed a milestone->epic->task chain for traceability tests."""
    milestone = _milestone(plan.id)
    session.add(milestone)
    await session.flush()
    epic = _epic(plan.id, milestone.id)
    session.add(epic)
    await session.flush()
    task = _task(plan.id, epic.id, code)
    session.add(task)
    await session.commit()
    return task


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_application_create_with_project_and_plan_provenance():
    """Create an application via the domain service and verify ownership,
    source plan provenance, status default and timestamps."""
    repo = ApplicationRepository()
    async with async_session_maker() as session:
        user, org, project, arch, plan = await _seed_approved_context(session, "1")

        application = await application_service.create_application(
            db=session,
            project_id=project.id,
            source_plan_id=plan.id,
            name="Incident Management",
            description="Application scaffold for incident management.",
            created_by=user.id,
        )

        assert application.id is not None
        assert application.project_id == project.id
        assert application.source_plan_id == plan.id
        assert application.name == "Incident Management"
        assert application.description == "Application scaffold for incident management."
        assert application.status == "DRAFT"
        assert application.created_at is not None
        assert application.updated_at is not None

        # project ownership is unambiguous
        stmt_proj = (
            select(Application)
            .where(Application.id == application.id)
            .options(selectinload(Application.project))
        )
        res_proj = await session.execute(stmt_proj)
        assert res_proj.scalars().first().project.name == project.name

        # source plan relationship resolves to the approved plan
        stmt = (
            select(Application)
            .where(Application.id == application.id)
            .options(selectinload(Application.source_plan))
        )
        res = await session.execute(stmt)
        fetched = res.scalars().first()
        assert fetched.source_plan is not None
        assert fetched.source_plan.id == plan.id
        assert fetched.source_plan.project_id == project.id

        # application lookup is project-scoped
        other_project_id = uuid.uuid4()
        assert await repo.get_by_id(session, other_project_id, application.id) is None
        assert await repo.get_by_id(session, project.id, application.id) is not None


@pytest.mark.anyio
async def test_application_lists_and_get_by_source_plan_are_project_scoped():
    """list_by_project and get_by_source_plan preserve ownership boundaries."""
    repo = ApplicationRepository()
    async with async_session_maker() as session:
        user, org, project, arch, plan = await _seed_approved_context(session, "2")

        app1 = await application_service.create_application(
            db=session, project_id=project.id, source_plan_id=plan.id, name="App One"
        )
        app2 = await application_service.create_application(
            db=session, project_id=project.id, source_plan_id=plan.id, name="App Two"
        )

        apps = await repo.list_by_project(session, project.id)
        assert len(apps) == 2
        assert {a.id for a in apps} == {app1.id, app2.id}

        # wrong project sees nothing
        assert await repo.list_by_project(session, uuid.uuid4()) == []

        by_plan = await repo.get_by_source_plan(session, project.id, plan.id)
        assert by_plan is not None
        assert by_plan.source_plan_id == plan.id

        # get_by_source_plan scoped: wrong project returns None
        assert await repo.get_by_source_plan(session, uuid.uuid4(), plan.id) is None


@pytest.mark.anyio
async def test_application_requires_approved_source_plan():
    """A source plan that is not APPROVED must be rejected."""
    async with async_session_maker() as session:
        user, org, project, arch, plan = await _seed_approved_context(
            session, "3", status="DRAFT"
        )

        with pytest.raises(SourcePlanNotApprovedError):
            await application_service.create_application(
                db=session,
                project_id=project.id,
                source_plan_id=plan.id,
                name="Illegal App",
            )
        await session.rollback()


@pytest.mark.anyio
async def test_application_cannot_reference_plan_of_another_project():
    """Service rejects a plan from another project; DB constraint rejects it too."""
    repo = ApplicationRepository()
    async with async_session_maker() as session:
        user, org, project_a, arch_a, plan_a = await _seed_approved_context(
            session, "4A"
        )
        user_b, org_b, project_b, arch_b, plan_b = await _seed_approved_context(
            session, "4B"
        )

        # Capture UUIDs up front: session.rollback() expires loaded objects and
        # accessing attributes afterwards would trigger an async lazy load.
        project_a_id, project_b_id, plan_a_id = project_a.id, project_b.id, plan_a.id

        # Service layer: building an application from project B but pointing at
        # project A's plan must be rejected.
        with pytest.raises(SourcePlanNotFoundError):
            await application_service.create_application(
                db=session,
                project_id=project_b_id,
                source_plan_id=plan_a_id,
                name="Cross project",
            )
        await session.rollback()

        # Database layer: the composite FK (project_id, source_plan_id) ->
        # project_plans(project_id, id) must reject a mismatched pair outright.
        bad = Application(
            id=uuid.uuid4(),
            project_id=project_b_id,
            source_plan_id=plan_a_id,
            name="Cross project",
        )
        session.add(bad)
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()

        # A valid application still creates fine through the repo.
        good = await repo.create(db=session, project_id=project_a_id,
                                 source_plan_id=plan_a_id, name="Valid App")
        await session.commit()
        assert good.id is not None


@pytest.mark.anyio
async def test_application_status_default_and_enforced_values():
    """Status defaults to DRAFT and only defined statuses are accepted."""
    async with async_session_maker() as session:
        user, org, project, arch, plan = await _seed_approved_context(session, "5")

        application = await application_service.create_application(
            db=session, project_id=project.id, source_plan_id=plan.id, name="Status App"
        )
        assert application.status == "DRAFT"

        # Allowed lifecycle statuses are accepted by the model.
        application.status = "GENERATING"
        await session.flush()
        application.status = "GENERATED"
        await session.flush()
        application.status = "FAILED"
        await session.flush()

        # Any other status is rejected by the DB check constraint.
        application.status = "PUBLISHED"
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()


# ---------------------------------------------------------------------------
# Modules
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_module_create_and_unique_code_within_application():
    """Modules belong to an application; code is unique within an application
    but may repeat across applications."""
    repo = ApplicationRepository()
    async with async_session_maker() as session:
        user, org, project, arch, plan = await _seed_approved_context(session, "6")
        # Capture UUIDs up front: session.rollback() expires loaded objects and
        # accessing attributes afterwards would trigger an async lazy load.
        project_id, plan_id = project.id, plan.id
        app = await application_service.create_application(
            db=session, project_id=project_id, source_plan_id=plan_id, name="Module App"
        )
        app_id = app.id

        m_auth = await application_service.create_module(
            db=session,
            project_id=project_id,
            application_id=app_id,
            module_code="authentication",
            name="Authentication",
            description="Login and access control.",
            module_type="BACKEND",
        )
        assert m_auth.module_code == "authentication"
        assert m_auth.name == "Authentication"
        assert m_auth.application_id == app_id
        assert m_auth.created_at is not None
        m_auth_id = m_auth.id

        m_notif = await application_service.create_module(
            db=session,
            project_id=project_id,
            application_id=app_id,
            module_code="notification",
            name="Notification",
        )
        await session.commit()

        modules = await repo.list_modules_by_application(session, app_id)
        assert {m.module_code for m in modules} == {"authentication", "notification"}

        # Duplicate module code within the same application is rejected.
        with pytest.raises(IntegrityError):
            await application_service.create_module(
                db=session,
                project_id=project_id,
                application_id=app_id,
                module_code="authentication",
                name="Duplicate auth",
            )
        await session.rollback()

        # Same module code allowed in a different application.
        other_app = await application_service.create_application(
            db=session, project_id=project_id, source_plan_id=plan_id, name="Other App"
        )
        dup = await application_service.create_module(
            db=session,
            project_id=project_id,
            application_id=other_app.id,
            module_code="authentication",
            name="Authentication (other app)",
        )
        await session.commit()
        assert dup.module_code == "authentication"
        assert dup.id != m_auth_id


@pytest.mark.anyio
async def test_module_lookup_cannot_cross_application_boundaries():
    """get_module_by_id scoped to application returns None for another app's module."""
    repo = ApplicationRepository()
    async with async_session_maker() as session:
        user, org, project, arch, plan = await _seed_approved_context(session, "7")
        app_a = await application_service.create_application(
            db=session, project_id=project.id, source_plan_id=plan.id, name="App A"
        )
        app_b = await application_service.create_application(
            db=session, project_id=project.id, source_plan_id=plan.id, name="App B"
        )
        m_a = await application_service.create_module(
            db=session, project_id=project.id, application_id=app_a.id,
            module_code="auth", name="Auth",
        )
        await session.commit()

        assert await repo.get_module_by_id(session, app_a.id, m_a.id) is not None
        # Looking up app A's module through app B returns nothing.
        assert await repo.get_module_by_id(session, app_b.id, m_a.id) is None
        # Scoped list only sees the application's own modules.
        assert await repo.list_modules_by_application(session, app_b.id) == []


# ---------------------------------------------------------------------------
# Artifacts
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_artifact_create_with_optional_module_and_unique_path():
    """Artifacts belong to an application, may attach to a module, and paths
    are unique within an application."""
    repo = ApplicationRepository()
    async with async_session_maker() as session:
        user, org, project, arch, plan = await _seed_approved_context(session, "8")
        # Capture UUIDs up front: session.rollback() expires loaded objects and
        # accessing attributes afterwards would trigger an async lazy load.
        project_id, plan_id = project.id, plan.id
        app = await application_service.create_application(
            db=session, project_id=project_id, source_plan_id=plan_id, name="Artifact App"
        )
        module = await application_service.create_module(
            db=session, project_id=project_id, application_id=app.id,
            module_code="dashboard", name="Dashboard",
        )
        await session.commit()

        artifact = await application_service.create_artifact(
            db=session,
            project_id=project_id,
            application_id=app.id,
            artifact_path="backend/src/main.py",
            module_id=module.id,
            artifact_type="FILE",
            content_metadata={"language": "python", "framework": "fastapi"},
        )
        assert artifact.artifact_path == "backend/src/main.py"
        assert artifact.application_id == app.id
        assert artifact.module_id == module.id
        assert artifact.artifact_type == "FILE"
        assert artifact.content_metadata == {"language": "python", "framework": "fastapi"}
        assert artifact.status == "PENDING"
        assert artifact.created_at is not None

        # Optional module relationship: artifact without a module.
        orphan = await application_service.create_artifact(
            db=session, project_id=project_id, application_id=app.id,
            artifact_path="README.md",
        )
        await session.commit()
        assert orphan.module_id is None
        orphan_id = orphan.id

        # list scoped by application and by module
        assert len(await repo.list_artifacts_by_application(session, app.id)) == 2
        module_artifacts = await repo.list_artifacts_by_module(session, app.id, module.id)
        assert len(module_artifacts) == 1
        assert module_artifacts[0].artifact_path == "backend/src/main.py"

        # Duplicate artifact path within the same application is rejected.
        with pytest.raises(IntegrityError):
            await application_service.create_artifact(
                db=session, project_id=project_id, application_id=app.id,
                artifact_path="README.md",
            )
        await session.rollback()

        # Same artifact path allowed in a different application.
        other_app = await application_service.create_application(
            db=session, project_id=project_id, source_plan_id=plan_id, name="Other App"
        )
        dup_artifact = await application_service.create_artifact(
            db=session, project_id=project_id, application_id=other_app.id,
            artifact_path="README.md",
        )
        await session.commit()
        assert dup_artifact.id != orphan_id


@pytest.mark.anyio
async def test_artifact_lookup_cannot_cross_application_boundaries():
    """get_artifact_by_id and list_artifacts_by_module are application-scoped."""
    repo = ApplicationRepository()
    async with async_session_maker() as session:
        user, org, project, arch, plan = await _seed_approved_context(session, "9")
        app_a = await application_service.create_application(
            db=session, project_id=project.id, source_plan_id=plan.id, name="App A"
        )
        app_b = await application_service.create_application(
            db=session, project_id=project.id, source_plan_id=plan.id, name="App B"
        )
        m_a = await application_service.create_module(
            db=session, project_id=project.id, application_id=app_a.id,
            module_code="core", name="Core",
        )
        artifact = await application_service.create_artifact(
            db=session, project_id=project.id, application_id=app_a.id,
            artifact_path="main.py", module_id=m_a.id,
        )
        await session.commit()

        assert await repo.get_artifact_by_id(session, app_a.id, artifact.id) is not None
        assert await repo.get_artifact_by_id(session, app_b.id, artifact.id) is None
        assert await repo.list_artifacts_by_module(session, app_b.id, m_a.id) == []
        assert await repo.list_artifacts_by_application(session, app_b.id) == []


@pytest.mark.anyio
async def test_artifact_status_default_and_enforced_values():
    """Artifact status defaults to PENDING; only defined values accepted."""
    async with async_session_maker() as session:
        user, org, project, arch, plan = await _seed_approved_context(session, "10")
        app = await application_service.create_application(
            db=session, project_id=project.id, source_plan_id=plan.id, name="Status App"
        )
        artifact = await application_service.create_artifact(
            db=session, project_id=project.id, application_id=app.id,
            artifact_path="main.py",
        )
        assert artifact.status == "PENDING"

        artifact.status = "GENERATED"
        await session.flush()
        artifact.status = "FAILED"
        await session.flush()

        artifact.status = "DEPLOYED"
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()


# ---------------------------------------------------------------------------
# Traceability
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_task_to_module_and_artifact_traceability():
    """A project task can be traced as the source of a module and an artifact."""
    repo = ApplicationRepository()
    async with async_session_maker() as session:
        user, org, project, arch, plan = await _seed_approved_context(session, "11")
        task = await _seed_task(session, project, user, plan, code="TASK-011")

        app = await application_service.create_application(
            db=session, project_id=project.id, source_plan_id=plan.id, name="Trace App"
        )
        module = await application_service.create_module(
            db=session, project_id=project.id, application_id=app.id,
            module_code="incident", name="Incident", source_task_id=task.id,
        )
        artifact = await application_service.create_artifact(
            db=session, project_id=project.id, application_id=app.id,
            artifact_path="incident/service.py", module_id=module.id,
            source_task_id=task.id,
        )
        await session.commit()

        # The linking columns are set on the child entities.
        assert module.source_task_id == task.id
        assert artifact.source_task_id == task.id

        # Repository traceability queries (project scoped).
        modules = await repo.list_modules_for_task(session, project.id, task.id)
        assert len(modules) == 1
        assert modules[0].id == module.id

        artifacts = await repo.list_artifacts_for_task(session, project.id, task.id)
        assert len(artifacts) == 1
        assert artifacts[0].id == artifact.id

        # Other project cannot see these traceability links.
        other_project_id = uuid.uuid4()
        assert await repo.list_modules_for_task(session, other_project_id, task.id) == []
        assert await repo.list_artifacts_for_task(session, other_project_id, task.id) == []


@pytest.mark.anyio
async def test_task_from_other_project_rejected_for_module_and_artifact():
    """Modules/artifacts cannot be traced to tasks of another project."""
    async with async_session_maker() as session:
        user_a, org_a, project_a, arch_a, plan_a = await _seed_approved_context(
            session, "12A"
        )
        task_a = await _seed_task(session, project_a, user_a, plan_a, code="TASK-012")

        user_b, org_b, project_b, arch_b, plan_b = await _seed_approved_context(
            session, "12B"
        )
        task_b = await _seed_task(session, project_b, user_b, plan_b, code="TASK-013")

        # Capture UUIDs up front: session.rollback() expires loaded objects and
        # accessing attributes afterwards would trigger an async lazy load.
        project_a_id, project_b_id, plan_a_id = project_a.id, project_b.id, plan_a.id
        task_a_id, task_b_id = task_a.id, task_b.id

        app_a = await application_service.create_application(
            db=session, project_id=project_a_id, source_plan_id=plan_a_id, name="App A"
        )
        app_a_id = app_a.id

        # Task from project B cannot source a module of an application in A.
        with pytest.raises(TaskNotInProjectError):
            await application_service.create_module(
                db=session, project_id=project_a_id, application_id=app_a_id,
                module_code="bad", name="Bad", source_task_id=task_b_id,
            )
        await session.rollback()

        # Task from project B cannot source an artifact of project A's application.
        with pytest.raises(TaskNotInProjectError):
            await application_service.create_artifact(
                db=session, project_id=project_a_id, application_id=app_a_id,
                artifact_path="bad.py", source_task_id=task_b_id,
            )
        await session.rollback()

        # A valid in-project task is accepted.
        ok_module = await application_service.create_module(
            db=session, project_id=project_a_id, application_id=app_a_id,
            module_code="ok", name="Ok", source_task_id=task_a_id,
        )
        await session.commit()
        assert ok_module.source_task_id == task_a_id


@pytest.mark.anyio
async def test_artifact_with_module_from_other_application_rejected():
    """An artifact cannot reference a module of another application."""
    async with async_session_maker() as session:
        user, org, project, arch, plan = await _seed_approved_context(session, "13")
        app_a = await application_service.create_application(
            db=session, project_id=project.id, source_plan_id=plan.id, name="App A"
        )
        app_b = await application_service.create_application(
            db=session, project_id=project.id, source_plan_id=plan.id, name="App B"
        )
        m_a = await application_service.create_module(
            db=session, project_id=project.id, application_id=app_a.id,
            module_code="auth", name="Auth",
        )
        await session.commit()

        with pytest.raises(ModuleNotInApplicationError):
            await application_service.create_artifact(
                db=session, project_id=project.id, application_id=app_b.id,
                artifact_path="wrong.py", module_id=m_a.id,
            )
        await session.rollback()


# ---------------------------------------------------------------------------
# Cascades
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_module_artifact_cascade_with_application():
    """Deleting an application cascades to its modules and artifacts."""
    async with async_session_maker() as session:
        user, org, project, arch, plan = await _seed_approved_context(session, "14")
        app = await application_service.create_application(
            db=session, project_id=project.id, source_plan_id=plan.id, name="Cascade App"
        )
        module = await application_service.create_module(
            db=session, project_id=project.id, application_id=app.id,
            module_code="core", name="Core",
        )
        artifact = await application_service.create_artifact(
            db=session, project_id=project.id, application_id=app.id,
            artifact_path="main.py", module_id=module.id,
        )
        await session.commit()

        await session.delete(app)
        await session.commit()

        stmt_mod = select(ApplicationModule).where(ApplicationModule.id == module.id)
        stmt_art = select(ApplicationArtifact).where(ApplicationArtifact.id == artifact.id)
        assert (await session.execute(stmt_mod)).scalars().first() is None
        assert (await session.execute(stmt_art)).scalars().first() is None