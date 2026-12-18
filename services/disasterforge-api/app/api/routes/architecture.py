import uuid
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import get_db
from app.api.dependencies import (
    get_current_user,
    require_project_member,
    RequireProjectRole
)
from app.models.user import User
from app.models.project import ProjectMembership
from app.schemas.architecture import (
    ArchitectureResponse,
    ArchitectureUpdate,
    ArchitectureComponentResponse,
    ArchitectureComponentUpdate,
    ArchitectureGenerationResponse,
    ArchitectureAnalysisRequest,
    ArchitectureRefinementRequest,
    ArchitectureRefinementResponse
)
from app.services.architecture import ArchitectureService

router = APIRouter()
architecture_service = ArchitectureService()

# =====================================================================
# 1. AI System Architecture Analysis & Generation
# =====================================================================

@router.post("/{project_id}/architectures/analyze", response_model=Dict[str, Any] if not hasattr(globals(), 'ArchitectureResponse') else Any)
async def analyze_architecture(
    project_id: uuid.UUID,
    req_in: ArchitectureAnalysisRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Triggers AI System Architecture & Design analysis on approved requirements.
    Rejects generation if no approved requirements exist.
    """
    try:
        res = await architecture_service.analyze_architecture(
            db=db,
            project_id=project_id,
            user_request=req_in.user_request,
            user_id=current_user.id
        )
        return res
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc)
        )

@router.post("/{project_id}/architectures/refine", response_model=ArchitectureRefinementResponse)
async def refine_architecture(
    project_id: uuid.UUID,
    req_in: ArchitectureRefinementRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Triggers AI refinement of an existing DRAFT architecture into a new DRAFT version.

    Reqejects missing/foreign bases (404), APPROVED/REJECTED bases (409),
    and empty refinement instructions (422).
    """
    try:
        res = await architecture_service.refine_architecture(
            db=db,
            project_id=project_id,
            base_architecture_id=req_in.base_architecture_id,
            refinement_instruction=req_in.refinement_instruction,
            user_id=current_user.id
        )
        return res
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc)
        )

# =====================================================================
# 2. Generation Audit Log History
# =====================================================================

@router.get("/{project_id}/architectures/generations", response_model=List[ArchitectureGenerationResponse])
async def list_architecture_generations(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Retrieves the list of AI system architecture generation runs for a project.
    """
    gens = await architecture_service.repo.list_generations(db, project_id)
    return gens

@router.get("/{project_id}/architectures/generations/{generation_id}", response_model=ArchitectureGenerationResponse)
async def get_architecture_generation(
    project_id: uuid.UUID,
    generation_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Retrieves specific generation run details.
    """
    gen = await architecture_service.repo.get_generation(db, project_id, generation_id)
    if not gen:
        raise HTTPException(status_code=404, detail="Generation run not found.")
    return gen

# =====================================================================
# 3. System Architecture Elements & CRUD
# =====================================================================

@router.get("/{project_id}/architectures", response_model=List[ArchitectureResponse])
async def list_architectures(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Lists system architectures for a project, sorted by version descending.
    """
    archs = await architecture_service.repo.list_for_project(db, project_id)
    return archs

@router.get("/{project_id}/architectures/{architecture_id}", response_model=ArchitectureResponse)
async def get_architecture(
    project_id: uuid.UUID,
    architecture_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Retrieves a specific project system architecture draft.
    """
    arch = await architecture_service.repo.get_by_id(db, project_id, architecture_id)
    if not arch:
        raise HTTPException(status_code=404, detail="Architecture configuration not found.")
    return arch

@router.patch("/{project_id}/architectures/{architecture_id}/components/{component_id}", response_model=ArchitectureComponentResponse)
async def update_component(
    project_id: uuid.UUID,
    architecture_id: uuid.UUID,
    component_id: uuid.UUID,
    comp_in: ArchitectureComponentUpdate,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Updates custom elements of an architecture component, transitioning provenance to AI_REFINED/HUMAN_REFINED.
    """
    comp = await architecture_service.update_component(
        db=db,
        project_id=project_id,
        arch_id=architecture_id,
        comp_id=component_id,
        name=comp_in.name,
        comp_type=comp_in.component_type,
        description=comp_in.description,
        responsibilities=comp_in.responsibilities,
        technology=comp_in.technology
    )
    return comp

# =====================================================================
# 4. Human Approval / Rejection Operations
# =====================================================================

@router.post("/{project_id}/architectures/{architecture_id}/approve", response_model=ArchitectureResponse)
async def approve_architecture(
    project_id: uuid.UUID,
    architecture_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(RequireProjectRole(["OWNER", "MANAGER", "RESEARCHER"]))
):
    """
    Explicitly approves the system architecture draft. Restricts approvals to OWNER, MANAGER, or RESEARCHER.
    Approved configurations are immutable.
    """
    arch = await architecture_service.approve_architecture(db, project_id, architecture_id, current_user.id)
    return arch

@router.post("/{project_id}/architectures/{architecture_id}/reject", response_model=ArchitectureResponse)
async def reject_architecture(
    project_id: uuid.UUID,
    architecture_id: uuid.UUID,
    rejection_reason: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Rejects the system architecture proposal.
    """
    arch = await architecture_service.reject_architecture(db, project_id, architecture_id, rejection_reason)
    return arch

# =====================================================================
# 5. Traceability Coverage Metrics calculation
# =====================================================================

@router.get("/{project_id}/architectures/{architecture_id}/coverage")
async def get_mapping_coverage(
    project_id: uuid.UUID,
    architecture_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Calculates the proportion of approved requirements that have at least one mapped architectural artifact.
    """
    cov = await architecture_service.calculate_mapping_coverage(db, project_id, architecture_id)
    return {"coverage_percentage": cov}
