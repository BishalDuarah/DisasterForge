import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import get_db
from app.api.dependencies import (
    get_current_user,
    require_project_member,
    RequireProjectRole
)
from app.models.user import User
from app.models.project import ProjectMembership
from app.schemas.requirement import (
    RequirementCreate,
    RequirementUpdate,
    RequirementResponse,
    RequirementAnalysisRequest,
    RequirementGenerationResponse,
    ProjectActorResponse,
    UseCaseResponse,
    UserStoryResponse,
    RequirementAnalysisResponse
)
from app.repositories.requirement import requirement_repository
from app.services.requirement import requirement_service

router = APIRouter()

# =====================================================================
# 1. AI Analysis & Generation
# =====================================================================

@router.post("/{project_id}/requirements/analyze", response_model=RequirementAnalysisResponse)
async def analyze_requirements(
    project_id: uuid.UUID,
    req_in: RequirementAnalysisRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Triggers AI Requirement Engineering analysis on a project description.
    Enforces project membership checks.
    """
    try:
        gen = await requirement_service.analyze_requirements(
            db=db,
            project_id=project_id,
            user_request=req_in.description,
            user_id=current_user.id
        )
        return gen
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Requirement Engineering generation failed: {exc}"
        )


@router.get("/{project_id}/requirements/generations", response_model=List[RequirementGenerationResponse])
async def list_generations(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Lists AI generation history for the project.
    """
    gens = await requirement_repository.list_generations_for_project(db, project_id)
    return gens


@router.get("/{project_id}/requirements/generations/{generation_id}", response_model=RequirementGenerationResponse)
async def get_generation(
    project_id: uuid.UUID,
    generation_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Retrieves a single generation record. Enforces project ownership constraints.
    """
    gen = await requirement_repository.get_generation_by_id(db, generation_id)
    if not gen or gen.project_id != project_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Generation record not found."
        )
    return gen


# =====================================================================
# 2. Requirements CRUD
# =====================================================================

@router.get("/{project_id}/requirements", response_model=List[RequirementResponse])
async def list_requirements(
    project_id: uuid.UUID,
    requirement_type: Optional[str] = None,
    requirement_status: Optional[str] = None,
    priority: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Lists project requirements with filter support.
    """
    reqs = await requirement_repository.list_for_project(
        db=db,
        project_id=project_id,
        type_filter=requirement_type,
        status_filter=requirement_status,
        priority_filter=priority
    )
    return reqs


@router.post("/{project_id}/requirements", response_model=RequirementResponse, status_code=status.HTTP_201_CREATED)
async def create_requirement(
    project_id: uuid.UUID,
    req_in: RequirementCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Creates a requirement manually (source is initialized as HUMAN_CREATED).
    """
    try:
        req = await requirement_service.create_manual_requirement(
            db=db,
            project_id=project_id,
            obj_in=req_in,
            user_id=current_user.id
        )
        return req
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc)
        )


@router.get("/{project_id}/requirements/{requirement_id}", response_model=RequirementResponse)
async def get_requirement(
    project_id: uuid.UUID,
    requirement_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Retrieves details of a requirement.
    """
    req = await requirement_repository.get_by_id(db, requirement_id)
    if not req or req.project_id != project_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Requirement not found."
        )
    return req


@router.patch("/{project_id}/requirements/{requirement_id}", response_model=RequirementResponse)
async def update_requirement(
    project_id: uuid.UUID,
    requirement_id: uuid.UUID,
    req_in: RequirementUpdate,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Updates requirement properties. Sets source to AI_REFINED / HUMAN_REFINED on material edits.
    """
    try:
        req = await requirement_service.update_requirement(
            db=db,
            project_id=project_id,
            req_id=requirement_id,
            obj_in=req_in
        )
        return req
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc)
        )


@router.post("/{project_id}/requirements/{requirement_id}/approve", response_model=RequirementResponse)
async def approve_requirement(
    project_id: uuid.UUID,
    requirement_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(RequireProjectRole(["OWNER", "MANAGER", "RESEARCHER"]))
):
    """
    Approves a requirement. Restricts approvals to OWNER, MANAGER, and RESEARCHER.
    """
    try:
        req = await requirement_service.approve_requirement(
            db=db,
            project_id=project_id,
            req_id=requirement_id,
            user_id=current_user.id
        )
        return req
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc)
        )


@router.post("/{project_id}/requirements/{requirement_id}/reject", response_model=RequirementResponse)
async def reject_requirement(
    project_id: uuid.UUID,
    requirement_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(RequireProjectRole(["OWNER", "MANAGER", "RESEARCHER"]))
):
    """
    Rejects a requirement. Restricts rejections to OWNER, MANAGER, and RESEARCHER.
    """
    try:
        req = await requirement_service.reject_requirement(
            db=db,
            project_id=project_id,
            req_id=requirement_id
        )
        return req
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc)
        )


# =====================================================================
# 3. Helpers to expose Traceability Artifacts
# =====================================================================

@router.get("/{project_id}/requirements-metadata/actors", response_model=List[ProjectActorResponse])
async def list_project_actors(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Lists all actors associated with the project.
    """
    actors = await requirement_repository.list_actors_for_project(db, project_id)
    return actors


@router.get("/{project_id}/requirements-metadata/use-cases", response_model=List[UseCaseResponse])
async def list_project_use_cases(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Lists all use cases for the project.
    """
    use_cases = await requirement_repository.list_use_cases_for_project(db, project_id)
    return use_cases


@router.get("/{project_id}/requirements-metadata/user-stories", response_model=List[UserStoryResponse])
async def list_project_user_stories(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Lists all user stories (with acceptance criteria) for the project.
    """
    stories = await requirement_repository.list_user_stories_for_project(db, project_id)
    return stories
