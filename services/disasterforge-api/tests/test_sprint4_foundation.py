import pytest
import uuid
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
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
    ProjectTaskDependency,
    ProjectPlanGeneration
)

@pytest.mark.anyio
async def test_planning_database_models_and_uniqueness():
    """
    Verifies that all Sprint 4.1 planning models can be successfully instantiated,
    saved to the database with correct foreign key mappings, and that the
    UNIQUE(project_id, version) constraint on project_plans is enforced.
    """
    async with async_session_maker() as session:
        # 1. Seed base models (User, Org, Project)
        user = User(
            id=uuid.uuid4(),
            name="Planner",
            email="planner@example.com",
            password_hash="hashed_pw_argon2",
            is_active=True
        )
        session.add(user)

        org = Organization(
            id=uuid.uuid4(),
            name="Response Agency"
        )
        session.add(org)
        await session.flush()

        project = Project(
            id=uuid.uuid4(),
            name="FloodShield Systems",
            description="Automatic response planning",
            disaster_type="flood",
            organization_id=org.id
        )
        session.add(project)
        await session.flush()

        # Seed requirement and architecture
        req = Requirement(
            id=uuid.uuid4(),
            project_id=project.id,
            requirement_code="FR-001",
            title="Citizen Distress Portal",
            description="Allows mobile coordinates transmission",
            requirement_type="FUNCTIONAL",
            priority="HIGH",
            source="AI_GENERATED",
            status="APPROVED"
        )
        session.add(req)

        arch = Architecture(
            id=uuid.uuid4(),
            project_id=project.id,
            version=1,
            title="Monolithic Architecture Proposal",
            architecture_style="MODULAR_MONOLITH",
            description="Core system monolith",
            status="APPROVED",
            source="AI_GENERATED",
            created_by=user.id
        )
        session.add(arch)
        await session.flush()

        # 2. Instantiate and save ProjectPlan
        plan = ProjectPlan(
            id=uuid.uuid4(),
            project_id=project.id,
            version=1,
            title="FloodShield Execution Plan",
            description="Sprint 4 execution map",
            status="DRAFT",
            source="AI_GENERATED",
            source_architecture_id=arch.id,
            source_architecture_version=arch.version,
            created_by=user.id,
            created_at=datetime.now(timezone.utc)
        )
        session.add(plan)
        await session.flush()

        # 3. Create Milestone
        milestone = ProjectMilestone(
            id=uuid.uuid4(),
            plan_id=plan.id,
            milestone_code="M-001",
            name="Infrastructure setup",
            description="Initialize databases and backend boilers",
            order_index=1,
            target_description="Migrated database tables",
            source="AI_GENERATED",
            requirements=[req]
        )
        session.add(milestone)

        # 4. Create Epic
        epic = ProjectEpic(
            id=uuid.uuid4(),
            plan_id=plan.id,
            milestone_id=milestone.id,
            epic_code="EPIC-001",
            name="Incident service",
            description="Core backend SOS APIs",
            priority="CRITICAL",
            order_index=1,
            source="AI_GENERATED",
            requirements=[req]
        )
        session.add(epic)
        await session.flush()

        # 5. Create Task
        task1 = ProjectTask(
            id=uuid.uuid4(),
            plan_id=plan.id,
            epic_id=epic.id,
            task_code="TASK-001",
            title="DB modeling",
            description="Create emergency schemas",
            task_type="DATABASE",
            priority="CRITICAL",
            status="TODO",
            estimated_effort=4.0,
            effort_unit="HOURS",
            order_index=1,
            source="AI_GENERATED"
        )
        task2 = ProjectTask(
            id=uuid.uuid4(),
            plan_id=plan.id,
            epic_id=epic.id,
            task_code="TASK-002",
            title="API route implementation",
            description="Write FastAPI posts handler",
            task_type="API",
            priority="HIGH",
            status="TODO",
            estimated_effort=8.0,
            effort_unit="HOURS",
            order_index=2,
            source="AI_GENERATED"
        )
        session.add(task1)
        session.add(task2)
        await session.flush()

        # Update parenting
        task2.parent_task_id = task1.id

        # 6. Create Task Dependency
        dep = ProjectTaskDependency(
            id=uuid.uuid4(),
            plan_id=plan.id,
            predecessor_task_id=task1.id,
            successor_task_id=task2.id,
            dependency_type="BLOCKS",
            description="FastAPI routes require DB persistence models to compile"
        )
        session.add(dep)

        # 7. Create Plan Generation Log
        gen = ProjectPlanGeneration(
            id=uuid.uuid4(),
            project_id=project.id,
            plan_id=plan.id,
            source_architecture_id=arch.id,
            source_architecture_version=arch.version,
            agent_type="project-planner",
            agent_version="v1",
            prompt_version="1.0",
            input_payload={"prompt": "build planning"},
            approved_requirement_snapshot=[{"id": str(req.id)}],
            approved_architecture_snapshot={"id": str(arch.id)},
            model_provider="mock",
            model_name="mock-model",
            status="GENERATED",
            created_by=user.id
        )
        session.add(gen)

        await session.commit()

        # 8. Query and verify relationships loaded correctly
        stmt = select(ProjectPlan).filter(ProjectPlan.id == plan.id)
        result = await session.execute(stmt)
        retrieved_plan = result.scalars().first()
        assert retrieved_plan is not None
        assert retrieved_plan.title == "FloodShield Execution Plan"

        # 9. Verify uniqueness constraint (project_id, version)
        duplicate_plan = ProjectPlan(
            id=uuid.uuid4(),
            project_id=project.id,
            version=1,  # Same version 1 for same project.id -> Violation
            title="Duplicate version plan",
            description="This should fail",
            status="DRAFT",
            source="AI_GENERATED",
            source_architecture_id=arch.id,
            source_architecture_version=arch.version,
            created_by=user.id
        )
        session.add(duplicate_plan)

        with pytest.raises(IntegrityError):
            await session.commit()

        await session.rollback()
