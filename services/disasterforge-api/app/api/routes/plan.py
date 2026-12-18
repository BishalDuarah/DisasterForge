import uuid
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import get_db
from app.api.dependencies import (
    get_current_user,
    require_project_member,
    RequireProjectRole,
)
from app.models.user import User
from app.models.project import ProjectMembership
from app.models.plan import (
    ProjectPlan,
    ProjectMilestone,
    ProjectEpic,
    ProjectTask,
    ProjectPlanGeneration,
)
from app.schemas.plan import (
    PlanGenerationRequest,
    ProjectPlanResponse,
    ProjectPlanSummary,
    PlanGenerationResponse,
    PlanStatusTransitionResponse,
)
from app.repositories.plan import plan_repository
from app.services.plan import project_planning_service, PlanNotFoundError
from app.services.plan_validator import PlanValidationError
from ai_engine.providers.base import LLMProviderError

PLAN_APPROVAL_ROLES = ["OWNER", "MANAGER", "RESEARCHER"]

router = APIRouter()


@router.post(
    "/{project_id}/plans/generate",
    response_model=ProjectPlanResponse,
)
async def generate_project_plan(
    project_id: uuid.UUID,
    req_in: PlanGenerationRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(require_project_member),
):
    """
    POST /api/v1/projects/{project_id}/plans/generate

    Triggers AI project-plan generation and persists the resulting plan.
    Thin HTTP layer over ProjectPlanningService.
    """
    if req_in.project_id != project_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="project_id in the request body does not match the project_id in the URL path.",
        )

    try:
        gen_result = await project_planning_service.generate_project_plan(
            db=db,
            project_id=project_id,
            user_request=req_in.user_request,
            user_id=current_user.id,
        )

        generation_id = uuid.UUID(gen_result["generation_id"])

        from ai_engine.agents.agents import ProjectPlanningResult
        planning_obj = ProjectPlanningResult.model_validate(
            gen_result["planning_result"]
        )

        plan = await project_planning_service.persist_project_plan(
            db=db,
            project_id=project_id,
            generation_id=generation_id,
            planning_result=planning_obj,
            created_by=current_user.id,
        )

        full_plan = await _load_full_plan(db, project_id, plan.id)
        return full_plan

    except LLMProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Planning generation failed: {exc}",
        )
    except PlanValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Planning generation failed: {exc}",
        )


# =====================================================================
# Sprint 4.4C — read-only plan endpoints
# =====================================================================

@router.get("/{project_id}/plans", response_model=List[ProjectPlanSummary])
async def list_plans(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member),
):
    """GET /api/v1/projects/{project_id}/plans

    Lists the plans for a project as lightweight summaries (newest first).
    """
    return await plan_repository.list_plans_by_project(db, project_id)


@router.get("/{project_id}/plans/latest", response_model=ProjectPlanResponse)
async def get_latest_plan(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member),
):
    """GET /api/v1/projects/{project_id}/plans/latest

    Returns the highest-version plan for the project.
    """
    plan = await plan_repository.get_latest_plan(db, project_id)
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No plan found for this project.",
        )
    return plan


@router.get(
    "/{project_id}/plans/versions/{version}", response_model=ProjectPlanResponse
)
async def get_plan_version(
    project_id: uuid.UUID,
    version: int,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member),
):
    """GET /api/v1/projects/{project_id}/plans/versions/{version}

    Returns the full plan for the requested version, scoped to the project.
    """
    plan = await plan_repository.get_plan_by_version(db, project_id, version)
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No plan found for this project and version.",
        )
    return plan


@router.get("/{project_id}/plans/{plan_id}", response_model=ProjectPlanResponse)
async def get_plan_by_id(
    project_id: uuid.UUID,
    plan_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member),
):
    """GET /api/v1/projects/{project_id}/plans/{plan_id}

    Returns the complete plan hierarchy for a plan that belongs to the project.
    Plans from another project return 404 (no cross-project existence leak).
    """
    plan = await plan_repository.get_plan_by_id(db, project_id, plan_id)
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Plan not found.",
        )
    return plan


@router.get(
    "/{project_id}/plans/generations/{generation_id}",
    response_model=PlanGenerationResponse,
)
async def get_plan_generation(
    project_id: uuid.UUID,
    generation_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member),
):
    """GET /api/v1/projects/{project_id}/plans/generations/{generation_id}

    Returns safe project-scoped generation/audit metadata. Never exposes
    input payloads, snapshots, or credentials.
    """
    generation: ProjectPlanGeneration | None = (
        await plan_repository.get_generation_by_id(db, project_id, generation_id)
    )
    if generation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Generation record not found.",
        )
    return generation


# =====================================================================
# Sprint 4.4D — plan status transition endpoints
# =====================================================================

@router.post(
    "/{project_id}/plans/{plan_id}/review",
    response_model=PlanStatusTransitionResponse,
)
async def submit_plan_for_review(
    project_id: uuid.UUID,
    plan_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(require_project_member),
):
    """POST /api/v1/projects/{project_id}/plans/{plan_id}/review

    Moves a DRAFT plan to IN_REVIEW for approval. Thin HTTP layer over
    ProjectPlanningService.transition_plan_status.
    """
    try:
        plan = await project_planning_service.transition_plan_status(
            db=db,
            project_id=project_id,
            plan_id=plan_id,
            target_status="IN_REVIEW",
            user_id=current_user.id,
        )
        return plan
    except PlanNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )


@router.post(
    "/{project_id}/plans/{plan_id}/approve",
    response_model=PlanStatusTransitionResponse,
)
async def approve_plan(
    project_id: uuid.UUID,
    plan_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(
        RequireProjectRole(PLAN_APPROVAL_ROLES)
    ),
):
    """POST /api/v1/projects/{project_id}/plans/{plan_id}/approve

    Moves an IN_REVIEW plan to APPROVED. Restricted to OWNER, MANAGER, or
    RESEARCHER. Runs full plan validation before approving.
    """
    try:
        plan = await project_planning_service.transition_plan_status(
            db=db,
            project_id=project_id,
            plan_id=plan_id,
            target_status="APPROVED",
            user_id=current_user.id,
        )
        return plan
    except PlanNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except PlanValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )


@router.post(
    "/{project_id}/plans/{plan_id}/reject",
    response_model=PlanStatusTransitionResponse,
)
async def reject_plan(
    project_id: uuid.UUID,
    plan_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(require_project_member),
):
    """POST /api/v1/projects/{project_id}/plans/{plan_id}/reject

    Moves an IN_REVIEW plan to REJECTED. Thin HTTP layer over
    ProjectPlanningService.transition_plan_status.
    """
    try:
        plan = await project_planning_service.transition_plan_status(
            db=db,
            project_id=project_id,
            plan_id=plan_id,
            target_status="REJECTED",
            user_id=current_user.id,
        )
        return plan
    except PlanNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )


async def _load_full_plan(
    db: AsyncSession,
    project_id: uuid.UUID,
    plan_id: uuid.UUID,
) -> ProjectPlan:
    stmt = (
        select(ProjectPlan)
        .where(ProjectPlan.id == plan_id, ProjectPlan.project_id == project_id)
        .options(
            selectinload(ProjectPlan.dependencies),
            selectinload(ProjectPlan.milestones)
            .selectinload(ProjectMilestone.requirements),
            selectinload(ProjectPlan.epics)
            .selectinload(ProjectEpic.requirements),
            selectinload(ProjectPlan.tasks),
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
        )
    )
    result = await db.execute(stmt)
    return result.scalar_one()