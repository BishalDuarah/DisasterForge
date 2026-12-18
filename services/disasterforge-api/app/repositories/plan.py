import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy import select, and_, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.models.plan import (
    ProjectPlan,
    ProjectMilestone,
    ProjectEpic,
    ProjectTask,
    ProjectTaskDependency,
    ProjectPlanGeneration,
)
from app.models.requirement import Requirement
from app.models.architecture import (
    ArchitectureComponent,
    ArchitectureApi,
    ArchitectureDataEntity,
)


def _plan_full_load_options():
    """selectinload options that fully load the plan hierarchy so it can be
    serialized with ProjectPlanResponse without triggering lazy-loading.

    Loads plan -> milestones -> epics -> tasks -> (requirements, components,
    apis, data_entities), plus milestone/epic requirements and top-level plan
    dependencies, epics, and tasks.
    """
    return (
        selectinload(ProjectPlan.dependencies),
        selectinload(ProjectPlan.milestones)
        .selectinload(ProjectMilestone.requirements),
        selectinload(ProjectPlan.milestones)
        .selectinload(ProjectMilestone.epics)
        .selectinload(ProjectEpic.requirements),
        selectinload(ProjectPlan.milestones)
        .selectinload(ProjectMilestone.epics)
        .selectinload(ProjectEpic.tasks)
        .selectinload(ProjectTask.requirements),
        selectinload(ProjectPlan.milestones)
        .selectinload(ProjectMilestone.epics)
        .selectinload(ProjectEpic.tasks)
        .selectinload(ProjectTask.components),
        selectinload(ProjectPlan.milestones)
        .selectinload(ProjectMilestone.epics)
        .selectinload(ProjectEpic.tasks)
        .selectinload(ProjectTask.apis),
        selectinload(ProjectPlan.milestones)
        .selectinload(ProjectMilestone.epics)
        .selectinload(ProjectEpic.tasks)
        .selectinload(ProjectTask.data_entities),
        selectinload(ProjectPlan.epics)
        .selectinload(ProjectEpic.requirements),
        selectinload(ProjectPlan.tasks),
    )


class PlanRepository:
    """
    Data-access layer for the project planning domain.

    Conventions:
      - All async, using SQLAlchemy 2.x select() style.
      - selectinload() preferred for relationships to avoid N+1.
      - project_id scoping enforced through the plan foreign key chain.
      - No business logic: no validation, approval, or cycle detection.
      - Transaction ownership belongs to the caller (service layer).
    """

    # =================================================================
    # ProjectPlan queries
    # =================================================================

    async def get_plan_by_id(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        plan_id: uuid.UUID,
    ) -> ProjectPlan | None:
        """Return a plan only if it belongs to the given project, with the full
        hierarchy eagerly loaded for ProjectPlanResponse serialization."""
        stmt = (
            select(ProjectPlan)
            .filter(
                and_(
                    ProjectPlan.id == plan_id,
                    ProjectPlan.project_id == project_id,
                )
            )
            .options(*_plan_full_load_options())
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_plans_by_project(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        status_filter: Optional[str] = None,
    ) -> List[ProjectPlan]:
        """List all plans for a project, optionally filtered by status. Ordered newest first."""
        stmt = select(ProjectPlan).filter(ProjectPlan.project_id == project_id)
        if status_filter:
            stmt = stmt.filter(ProjectPlan.status == status_filter)
        stmt = stmt.order_by(ProjectPlan.version.desc())
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def get_plan_by_version(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        version: int,
    ) -> ProjectPlan | None:
        """Retrieve a specific plan version for a project, with the full
        hierarchy eagerly loaded."""
        stmt = (
            select(ProjectPlan)
            .filter(
                and_(
                    ProjectPlan.project_id == project_id,
                    ProjectPlan.version == version,
                )
            )
            .options(*_plan_full_load_options())
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def get_latest_plan(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
    ) -> ProjectPlan | None:
        """Return the highest-version plan for a project, with the full
        hierarchy eagerly loaded."""
        subq = (
            select(func.max(ProjectPlan.version))
            .filter(ProjectPlan.project_id == project_id)
            .scalar_subquery()
        )
        stmt = (
            select(ProjectPlan)
            .filter(
                and_(
                    ProjectPlan.project_id == project_id,
                    ProjectPlan.version == subq,
                )
            )
            .options(*_plan_full_load_options())
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def get_max_version(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
    ) -> int:
        """Return the current maximum plan version for a project, or 0 if none exist."""
        stmt = select(func.max(ProjectPlan.version)).filter(
            ProjectPlan.project_id == project_id
        )
        res = await db.execute(stmt)
        val = res.scalar()
        return val if val is not None else 0

    # =================================================================
    # ProjectMilestone queries
    # =================================================================

    async def get_milestone_by_id(
        self,
        db: AsyncSession,
        milestone_id: uuid.UUID,
        plan_id: Optional[uuid.UUID] = None,
    ) -> ProjectMilestone | None:
        """Return a milestone by ID, optionally scoped to a specific plan."""
        stmt = select(ProjectMilestone).filter(ProjectMilestone.id == milestone_id)
        if plan_id is not None:
            stmt = stmt.filter(ProjectMilestone.plan_id == plan_id)
        stmt = stmt.options(selectinload(ProjectMilestone.requirements))
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_milestones_by_plan(
        self,
        db: AsyncSession,
        plan_id: uuid.UUID,
    ) -> List[ProjectMilestone]:
        """List all milestones for a plan ordered by order_index."""
        stmt = (
            select(ProjectMilestone)
            .filter(ProjectMilestone.plan_id == plan_id)
            .options(selectinload(ProjectMilestone.requirements))
            .order_by(ProjectMilestone.order_index)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    # =================================================================
    # ProjectEpic queries
    # =================================================================

    async def get_epic_by_id(
        self,
        db: AsyncSession,
        epic_id: uuid.UUID,
        plan_id: Optional[uuid.UUID] = None,
    ) -> ProjectEpic | None:
        """Return an epic by ID, optionally scoped to a specific plan."""
        stmt = select(ProjectEpic).filter(ProjectEpic.id == epic_id)
        if plan_id is not None:
            stmt = stmt.filter(ProjectEpic.plan_id == plan_id)
        stmt = stmt.options(selectinload(ProjectEpic.requirements))
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_epics_by_plan(
        self,
        db: AsyncSession,
        plan_id: uuid.UUID,
    ) -> List[ProjectEpic]:
        """List all epics for a plan ordered by order_index."""
        stmt = (
            select(ProjectEpic)
            .filter(ProjectEpic.plan_id == plan_id)
            .options(selectinload(ProjectEpic.requirements))
            .order_by(ProjectEpic.order_index)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def list_epics_by_milestone(
        self,
        db: AsyncSession,
        milestone_id: uuid.UUID,
    ) -> List[ProjectEpic]:
        """List all epics belonging to a milestone ordered by order_index."""
        stmt = (
            select(ProjectEpic)
            .filter(ProjectEpic.milestone_id == milestone_id)
            .order_by(ProjectEpic.order_index)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    # =================================================================
    # ProjectTask queries
    # =================================================================

    async def get_task_by_id(
        self,
        db: AsyncSession,
        task_id: uuid.UUID,
        plan_id: Optional[uuid.UUID] = None,
    ) -> ProjectTask | None:
        """Return a task by ID, optionally scoped to a specific plan."""
        stmt = (
            select(ProjectTask)
            .filter(ProjectTask.id == task_id)
        )
        if plan_id is not None:
            stmt = stmt.filter(ProjectTask.plan_id == plan_id)
        stmt = stmt.options(
            selectinload(ProjectTask.requirements),
            selectinload(ProjectTask.components),
            selectinload(ProjectTask.apis),
            selectinload(ProjectTask.data_entities),
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_tasks_by_plan(
        self,
        db: AsyncSession,
        plan_id: uuid.UUID,
    ) -> List[ProjectTask]:
        """List all tasks for a plan ordered by order_index."""
        stmt = (
            select(ProjectTask)
            .filter(ProjectTask.plan_id == plan_id)
            .order_by(ProjectTask.order_index)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def list_tasks_by_epic(
        self,
        db: AsyncSession,
        epic_id: uuid.UUID,
    ) -> List[ProjectTask]:
        """List all tasks belonging to an epic ordered by order_index."""
        stmt = (
            select(ProjectTask)
            .filter(ProjectTask.epic_id == epic_id)
            .order_by(ProjectTask.order_index)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def list_root_tasks(
        self,
        db: AsyncSession,
        plan_id: uuid.UUID,
    ) -> List[ProjectTask]:
        """List tasks with no parent (root tasks) for a plan ordered by order_index."""
        stmt = (
            select(ProjectTask)
            .filter(
                and_(
                    ProjectTask.plan_id == plan_id,
                    ProjectTask.parent_task_id.is_(None),
                )
            )
            .order_by(ProjectTask.order_index)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def list_child_tasks(
        self,
        db: AsyncSession,
        parent_task_id: uuid.UUID,
    ) -> List[ProjectTask]:
        """List direct subtasks of a parent task ordered by order_index."""
        stmt = (
            select(ProjectTask)
            .filter(ProjectTask.parent_task_id == parent_task_id)
            .order_by(ProjectTask.order_index)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    # =================================================================
    # ProjectTaskDependency queries
    # =================================================================

    async def get_dependency_by_id(
        self,
        db: AsyncSession,
        dependency_id: uuid.UUID,
        plan_id: Optional[uuid.UUID] = None,
    ) -> ProjectTaskDependency | None:
        """Return a task dependency by ID, optionally scoped to a plan."""
        stmt = select(ProjectTaskDependency).filter(ProjectTaskDependency.id == dependency_id)
        if plan_id is not None:
            stmt = stmt.filter(ProjectTaskDependency.plan_id == plan_id)
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_dependencies_by_plan(
        self,
        db: AsyncSession,
        plan_id: uuid.UUID,
    ) -> List[ProjectTaskDependency]:
        """List all task dependencies for a plan."""
        stmt = (
            select(ProjectTaskDependency)
            .filter(ProjectTaskDependency.plan_id == plan_id)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def list_dependencies_for_task(
        self,
        db: AsyncSession,
        task_id: uuid.UUID,
    ) -> List[ProjectTaskDependency]:
        """List all dependency records where the task is either predecessor or successor."""
        stmt = (
            select(ProjectTaskDependency)
            .filter(
                or_(
                    ProjectTaskDependency.predecessor_task_id == task_id,
                    ProjectTaskDependency.successor_task_id == task_id,
                )
            )
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    # =================================================================
    # ProjectPlanGeneration queries
    # =================================================================

    async def get_generation_by_id(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
    ) -> ProjectPlanGeneration | None:
        """Return a generation record scoped to a project."""
        stmt = select(ProjectPlanGeneration).filter(
            ProjectPlanGeneration.id == generation_id,
            ProjectPlanGeneration.project_id == project_id,
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_generations_by_project(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
    ) -> List[ProjectPlanGeneration]:
        """List all generation records for a project, newest first."""
        stmt = (
            select(ProjectPlanGeneration)
            .filter(ProjectPlanGeneration.project_id == project_id)
            .order_by(ProjectPlanGeneration.created_at.desc())
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def list_generations_by_plan(
        self,
        db: AsyncSession,
        plan_id: uuid.UUID,
    ) -> List[ProjectPlanGeneration]:
        """List all generation records associated with a specific plan, newest first."""
        stmt = (
            select(ProjectPlanGeneration)
            .filter(ProjectPlanGeneration.plan_id == plan_id)
            .order_by(ProjectPlanGeneration.created_at.desc())
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    # =================================================================
    # ProjectPlanGeneration — create / update
    # =================================================================

    async def create_generation(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        source_architecture_id: uuid.UUID,
        source_architecture_version: int,
        agent_type: str,
        agent_version: str,
        prompt_version: str,
        model_provider: str,
        model_name: str,
        input_payload: Dict[str, Any],
        approved_requirement_snapshot: List[Dict[str, Any]],
        approved_architecture_snapshot: Dict[str, Any],
        created_by: Optional[uuid.UUID] = None,
    ) -> ProjectPlanGeneration:
        db_obj = ProjectPlanGeneration(
            project_id=project_id,
            source_architecture_id=source_architecture_id,
            source_architecture_version=source_architecture_version,
            agent_type=agent_type,
            agent_version=agent_version,
            prompt_version=prompt_version,
            model_provider=model_provider,
            model_name=model_name,
            input_payload=input_payload,
            approved_requirement_snapshot=approved_requirement_snapshot,
            approved_architecture_snapshot=approved_architecture_snapshot,
            status="RUNNING",
            created_by=created_by,
        )
        db.add(db_obj)
        await db.flush()
        return db_obj

    async def update_generation(
        self,
        db: AsyncSession,
        db_obj: ProjectPlanGeneration,
        status: str,
        output_payload: Optional[Dict[str, Any]] = None,
        latency_ms: Optional[int] = None,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        total_tokens: Optional[int] = None,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
    ) -> ProjectPlanGeneration:
        db_obj.status = status
        db_obj.completed_at = datetime.now(timezone.utc)
        if output_payload is not None:
            db_obj.output_payload = output_payload
        if latency_ms is not None:
            db_obj.latency_ms = latency_ms
        if input_tokens is not None:
            db_obj.input_tokens = input_tokens
        if output_tokens is not None:
            db_obj.output_tokens = output_tokens
        if total_tokens is not None:
            db_obj.total_tokens = total_tokens
        if error_code is not None:
            db_obj.error_code = error_code
        if error_message is not None:
            db_obj.error_message = error_message
        db.add(db_obj)
        await db.flush()
        return db_obj

    # =================================================================
    # Traceability queries
    # =================================================================

    async def list_requirements_for_task(
        self,
        db: AsyncSession,
        task_id: uuid.UUID,
    ) -> List[Requirement]:
        """Return all requirements mapped to a specific task via task_requirements table."""
        stmt = (
            select(ProjectTask)
            .filter(ProjectTask.id == task_id)
            .options(selectinload(ProjectTask.requirements))
        )
        res = await db.execute(stmt)
        task = res.scalars().first()
        return task.requirements if task else []

    async def list_tasks_for_requirement(
        self,
        db: AsyncSession,
        requirement_id: uuid.UUID,
        plan_id: Optional[uuid.UUID] = None,
    ) -> List[ProjectTask]:
        """Return all tasks mapped to a requirement (via task_requirements). Optionally plan-scoped."""
        stmt = (
            select(ProjectTask)
            .filter(ProjectTask.requirements.any(Requirement.id == requirement_id))
        )
        if plan_id is not None:
            stmt = stmt.filter(ProjectTask.plan_id == plan_id)
        stmt = stmt.order_by(ProjectTask.order_index)
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def list_components_for_task(
        self,
        db: AsyncSession,
        task_id: uuid.UUID,
    ) -> List[ArchitectureComponent]:
        """Return all architecture components mapped to a task via task_components table."""
        stmt = (
            select(ProjectTask)
            .filter(ProjectTask.id == task_id)
            .options(selectinload(ProjectTask.components))
        )
        res = await db.execute(stmt)
        task = res.scalars().first()
        return task.components if task else []

    async def list_apis_for_task(
        self,
        db: AsyncSession,
        task_id: uuid.UUID,
    ) -> List[ArchitectureApi]:
        """Return all architecture APIs mapped to a task via task_apis table."""
        stmt = (
            select(ProjectTask)
            .filter(ProjectTask.id == task_id)
            .options(selectinload(ProjectTask.apis))
        )
        res = await db.execute(stmt)
        task = res.scalars().first()
        return task.apis if task else []

    async def list_data_entities_for_task(
        self,
        db: AsyncSession,
        task_id: uuid.UUID,
    ) -> List[ArchitectureDataEntity]:
        """Return all data entities mapped to a task via task_data_entities table."""
        stmt = (
            select(ProjectTask)
            .filter(ProjectTask.id == task_id)
            .options(selectinload(ProjectTask.data_entities))
        )
        res = await db.execute(stmt)
        task = res.scalars().first()
        return task.data_entities if task else []


plan_repository = PlanRepository()
