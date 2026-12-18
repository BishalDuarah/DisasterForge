import uuid
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import get_db
from app.repositories.project import project_repository
from app.repositories.organization import org_repository
from app.repositories.user import user_repository
from app.services.project import project_service
from app.schemas.project import (
    ProjectCreate,
    ProjectUpdate,
    ProjectResponse,
    ProjectMemberResponse,
    ProjectMemberCreate,
    ProjectMemberUpdate
)
from app.api.dependencies import (
    get_current_user,
    require_project_member,
    RequireProjectRole
)
from app.models.user import User
from app.models.project import ProjectMembership

router = APIRouter()

@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    project_in: ProjectCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Creates a new project. The creator becomes the project OWNER.
    Checks that the creator is a member of the parent organization.
    """
    try:
        project = await project_service.create_project(
            db,
            name=project_in.name,
            description=project_in.description,
            disaster_type=project_in.disaster_type,
            org_id=project_in.organization_id,
            creator_id=current_user.id
        )
        return project
    except ValueError as val_err:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(val_err)
        )


@router.get("", response_model=List[ProjectResponse])
async def list_projects(
    organization_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Lists all projects the user is authorized to access.
    Optionally filters by parent organization (verifies membership).
    """
    if organization_id is not None:
        # Check org membership
        org_membership = await org_repository.get_member(db, organization_id, current_user.id)
        if not org_membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this organization."
            )

    projects = await project_repository.list_for_user(db, current_user.id, organization_id)
    return projects


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Gets details of a specific project. Requires project membership.
    """
    project = await project_repository.get_by_id(db, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found."
        )
    return project


@router.patch("/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: uuid.UUID,
    project_in: ProjectUpdate,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(RequireProjectRole(["OWNER", "MANAGER"]))
):
    """
    Updates project properties. Requires project OWNER or MANAGER role.
    """
    project = await project_repository.get_by_id(db, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found."
        )
    updated_proj = await project_repository.update(db, project, project_in)
    await db.commit()
    await db.refresh(updated_proj)
    return updated_proj


@router.post("/{project_id}/archive", response_model=ProjectResponse)
async def archive_project(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(RequireProjectRole(["OWNER", "MANAGER"]))
):
    """
    Archives a project. Requires project OWNER or MANAGER.
    """
    project = await project_repository.get_by_id(db, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found."
        )

    # Update status to ARCHIVED
    project.status = "ARCHIVED"
    await db.commit()
    await db.refresh(project)
    return project


# --- Project Membership Routes ---

@router.get("/{project_id}/members", response_model=List[ProjectMemberResponse])
async def list_project_members(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(require_project_member)
):
    """
    Lists all members of the project. Requires project membership.
    """
    member_pairs = await project_repository.list_members(db, project_id)

    response = []
    for m, u in member_pairs:
        response.append({
            "user_id": m.user_id,
            "project_id": m.project_id,
            "role": m.role,
            "name": u.name,
            "email": u.email,
            "created_at": m.created_at
        })
    return response


@router.post("/{project_id}/members", response_model=ProjectMemberResponse, status_code=status.HTTP_201_CREATED)
async def add_project_member(
    project_id: uuid.UUID,
    member_in: ProjectMemberCreate,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(RequireProjectRole(["OWNER", "MANAGER"]))
):
    """
    Adds a user to the project. Requires project OWNER or MANAGER.
    Verifies that the user belongs to the project's parent organization first.
    """
    project = await project_repository.get_by_id(db, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found."
        )

    # Verify user exists
    target_user = await user_repository.get_by_id(db, member_in.user_id)
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found."
        )

    # 1. Enforce that project members must belong to the organization
    org_membership = await org_repository.get_member(db, project.organization_id, member_in.user_id)
    if not org_membership:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User must be a member of the parent organization before being added to this project."
        )

    # 2. Check if already a member of the project
    existing_member = await project_repository.get_member(db, project_id, member_in.user_id)
    if existing_member:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User is already a member of this project."
        )

    # Prevent non-owners from adding owners
    if member_in.role == "OWNER" and membership.role != "OWNER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only project owners can add other project owners."
        )

    m = await project_repository.add_member(db, project_id, member_in.user_id, member_in.role)
    await db.commit()

    return {
        "user_id": m.user_id,
        "project_id": m.project_id,
        "role": m.role,
        "name": target_user.name,
        "email": target_user.email,
        "created_at": m.created_at
    }


@router.patch("/{project_id}/members/{user_id}", response_model=ProjectMemberResponse)
async def update_project_member(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    member_in: ProjectMemberUpdate,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(RequireProjectRole(["OWNER", "MANAGER"]))
):
    """
    Updates the role of a project member. Requires project OWNER or MANAGER.
    """
    target_membership = await project_repository.get_member(db, project_id, user_id)
    if not target_membership:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Membership record not found."
        )

    # Validate role promotion bounds
    if target_membership.role == "OWNER" and membership.role != "OWNER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only project owners can modify other project owner roles."
        )
    if member_in.role == "OWNER" and membership.role != "OWNER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only project owners can promote members to OWNER."
        )

    # Check last owner guard
    if target_membership.role == "OWNER" and member_in.role != "OWNER":
        owner_count = await project_repository.get_owner_count(db, project_id)
        if owner_count <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot demote the last OWNER of this project."
            )

    updated_m = await project_repository.update_member_role(db, target_membership, member_in.role)
    await db.commit()

    target_user = await user_repository.get_by_id(db, user_id)
    return {
        "user_id": updated_m.user_id,
        "project_id": updated_m.project_id,
        "role": updated_m.role,
        "name": target_user.name,
        "email": target_user.email,
        "created_at": updated_m.created_at
    }


@router.delete("/{project_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_project_member(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: ProjectMembership = Depends(RequireProjectRole(["OWNER", "MANAGER"]))
):
    """
    Removes a member from the project. Requires project OWNER or MANAGER.
    """
    target_membership = await project_repository.get_member(db, project_id, user_id)
    if not target_membership:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Membership record not found."
        )

    if target_membership.role == "OWNER" and membership.role != "OWNER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only project owners can remove other project owners."
        )

    # Check last owner guard
    if target_membership.role == "OWNER":
        owner_count = await project_repository.get_owner_count(db, project_id)
        if owner_count <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot remove the last OWNER of this project."
            )

    await project_repository.remove_member(db, target_membership)
    await db.commit()
